from django.conf import settings

from base.services import CountryService
from core.services import (
    CreateMixin,
    DeleteMixin,
    ReadMixin,
    ResequenceMixin,
    Service,
    ServiceBase,
    UpdateMixin,
)
from contact.cbe import CbeClient
from contact.models import Contact, ContactBankAccount, ContactTag
from contact.schemas import (
    ContactBankAccountCreateSchema,
    ContactBankAccountUpdateSchema,
    ContactCreateSchema,
    ContactTagCreateSchema,
    ContactTagUpdateSchema,
    ContactUpdateSchema,
)


class ContactTagService(
    CreateMixin[ContactTagCreateSchema],
    ReadMixin,
    UpdateMixin[ContactTagUpdateSchema],
    DeleteMixin,
    ServiceBase[ContactTag],
):
    pass


class ContactService(
    CreateMixin[ContactCreateSchema],
    ReadMixin,
    UpdateMixin[ContactUpdateSchema],
    DeleteMixin,
    ServiceBase[Contact],
):
    """A person or a company.

    Which fields a contact may fill depends on its type. The check constraint of
    the model holds the line, but only reports an unkeyed integrity error: the
    rules are restated here to name the faulty field. That the parent is a company
    has no constraint at all, since it reads another row.
    """

    # Filled by a person only, and by a company only.
    PERSON_FIELDS = ("first_name", "last_name", "birth_date", "parent")
    COMPANY_FIELDS = ("name", "vat")

    def validate_data(self, data, instance):
        error = self.ValidationError({})

        # An update only carries the fields it changes: the others are read from
        # the record. Relations arrive resolved, as instances.
        def value(field_name):
            if field_name in data:
                return data[field_name]
            if instance is None:
                return None
            if field_name == "parent":
                return instance.parent_id  # costs no query
            return getattr(instance, field_name)

        is_company = value("is_company") or False

        if is_company:
            for field_name in self.PERSON_FIELDS:
                # `is not None`, blank included: the constraint wants NULL.
                if value(field_name) is not None:
                    error.add_message("A company cannot have this field.", key=field_name)
            # Blank too: `blank=True` only because a person has none.
            if not value("name"):
                error.add_message("A company must have a name.", key="name")
        else:
            for field_name in self.COMPANY_FIELDS:
                if value(field_name) is not None:
                    error.add_message("A person cannot have this field.", key=field_name)
            if not value("last_name"):
                error.add_message("A person must have a last name.", key="last_name")

            parent = data.get("parent")
            if parent is not None:
                if not parent.is_company:
                    error.add_message("The parent must be a company.", key="parent")
                elif instance is not None and parent.pk == instance.pk:
                    error.add_message("A contact cannot be its own company.", key="parent")

        # A company turned into a person would leave its persons under a person.
        # Only when the type changes: the query is not worth it otherwise.
        if (
            instance is not None
            and instance.is_company
            and not is_company
            and instance.children.exists()
        ):
            error.add_message(
                "This company still has contacts: detach them first.", key="is_company"
            )

        if error:
            raise error


class ContactBankAccountService(
    CreateMixin[ContactBankAccountCreateSchema],
    ReadMixin,
    UpdateMixin[ContactBankAccountUpdateSchema],
    DeleteMixin,
    ResequenceMixin,
    ServiceBase[ContactBankAccount],
):
    """A bank account of a contact.

    No `validate_data`: the IBAN and the BIC are judged by the validators of
    their fields, which `to_internal_values` runs on both write paths, and the
    contact is resolved through `ContactService`, so an account can only be
    opened on a contact the caller reaches.
    """


class CompanyRegistryNotSetUp(Exception):
    """ No key for the CBE API (`VAT_CBEAPI_KEY`): the lookup is off. """


class CompanyLookupService(Service):
    """ Companies looked up in the CBE, the Belgian register, to prefill a contact.

    A `Service` bound to no model, like `authentication.services.AuthService`:
    what it returns is an entry of the register, not a record, and nothing is
    stored. Each entry comes in the shape of `ContactSchema`, with what a
    record has and the register has not (`id`, dates, tags) left out, hence
    `None` on the wire, so that a client reads it as the contact it is about to
    create.
    """

    async def by_vat(self, vat: str) -> list[dict]:
        """ The company of that VAT number, as a list of zero or one entry.

        `vat` is the 10 digits of the enterprise number, validated by the path
        schema: an invalid number never costs a call to the register.
        """
        company = await self._client().get_company(vat)
        return await self._to_contacts([company] if company else [])

    async def by_name(self, term: str) -> list[dict]:
        return await self._to_contacts(await self._client().search_companies(term))

    def _client(self) -> CbeClient:
        if settings.VAT_CBEAPI_KEY is None:
            raise CompanyRegistryNotSetUp()
        return CbeClient(settings.VAT_CBEAPI_KEY)

    async def _to_contacts(self, companies: list[dict]) -> list[dict]:
        # A company struck off the register cannot become a new contact.
        companies = [company for company in companies if company.get("status") != "deleted"]

        # The countries of all the entries in one query, through their service.
        codes = {
            (company.get("address") or {}).get("country_code")
            for company in companies
        } - {None}
        countries = {}
        if codes:
            queryset = await self.env.get(CountryService).read(filters={"code__in": codes})
            countries = {country.code: country async for country in queryset}

        return [self._to_contact(company, countries) for company in companies]

    @staticmethod
    def _to_contact(company: dict, countries: dict) -> dict:
        address = company.get("address") or {}
        contact_infos = company.get("contact_infos") or {}
        # `cbe_number_formatted` rather than `cbe_number`: the latter comes as an
        # integer, without the leading zero of the enterprise number.
        digits = "".join(char for char in company["cbe_number_formatted"] if char.isdigit())
        number = address.get("street_number")
        if number and address.get("box"):
            number = f"{number}/{address['box']}"
        contact = {
            "is_company": True,
            "display_name": company["denomination"],
            "name": company["denomination"],
            "vat": f"BE{digits}",
            "email": contact_infos.get("email"),
            # The register has a phone number, the contact a mobile one only.
            "mobile": contact_infos.get("phone"),
            "number": number,
            "street": address.get("street"),
            "zip": address.get("post_code"),
            "city": address.get("city"),
            "country": countries.get(address.get("country_code")),
        }
        # Empty values left out rather than set to `None`: every field of
        # `ContactSchema` is optional, but `create_date` and the like are not
        # nullable. A missing key takes the default, `None`, unvalidated.
        # Except `id`, whose default draws a new ULID: an id that names no
        # record would read as one that does.
        return {"id": None, **{key: value for key, value in contact.items() if value}}
