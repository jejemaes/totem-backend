from django.db import models
from django.db.models import Q

from base.validators import BIC_PATTERN, IBAN_PATTERN, compact_bic, compact_iban, validate_bic, validate_iban
from core.orm.fields import ULIDField


class ContactBankAccountQuerySet(models.QuerySet):
    """Stores the IBAN and the BIC in their electronic form whoever writes them,
    as the format constraints require: an IBAN typed with its spaces is then the
    same account as the one typed without, for the unicity too."""

    def bulk_create(self, objs, *args, **kwargs):
        for obj in objs:
            obj.iban = compact_iban(obj.iban)
            obj.bic = compact_bic(obj.bic)
        return super().bulk_create(objs, *args, **kwargs)

    def update(self, **kwargs):
        if "iban" in kwargs:
            kwargs["iban"] = compact_iban(kwargs["iban"])
        if "bic" in kwargs:
            kwargs["bic"] = compact_bic(kwargs["bic"])
        return super().update(**kwargs)


class ContactBankAccount(models.Model):
    """A bank account of a contact, person or company.

    A model of its own rather than an array of IBANs on the contact: an account
    carries its BIC and its rank, and a payment may one day name the account it
    was paid to.
    """

    id = ULIDField("ID", primary_key=True)
    # `CASCADE`: an account means nothing without its holder.
    contact = models.ForeignKey(
        "contact.Contact",
        on_delete=models.CASCADE,
        related_name="bank_accounts",
        verbose_name="Contact",
    )
    sequence = models.IntegerField(
        "Sequence", default=10,
        help_text="Rank among the accounts of the contact, the main one first.")
    iban = models.CharField(
        "IBAN",
        max_length=34,
        validators=[validate_iban],
        help_text="Stored upper case, without spaces.",
    )
    bic = models.CharField(
        "BIC",
        max_length=11,
        null=True,
        blank=True,
        validators=[validate_bic],
        help_text="Stored upper case, without spaces.",
    )

    objects = ContactBankAccountQuerySet.as_manager()

    class Meta:
        verbose_name = "Contact Bank Account"
        verbose_name_plural = "Contact Bank Accounts"
        constraints = [
            # Per contact only: a joint account is held by two persons.
            models.UniqueConstraint(
                fields=["contact", "iban"],
                name="unique_contact_bank_account_iban",
                violation_error_message="This contact already has this bank account.",
            ),
            models.CheckConstraint(
                condition=Q(iban__regex=IBAN_PATTERN),
                name="contact_bank_account_iban_format",
                violation_error_message="The IBAN must be stored upper case, without spaces.",
            ),
            models.CheckConstraint(
                condition=Q(bic__isnull=True) | Q(bic__regex=BIC_PATTERN),
                name="contact_bank_account_bic_format",
                violation_error_message="The BIC must be stored upper case, without spaces.",
            ),
        ]

    def __str__(self):
        return self.iban

    def save(self, *args, **kwargs):
        # Not through the QuerySet either.
        self.iban = compact_iban(self.iban)
        self.bic = compact_bic(self.bic)
        super().save(*args, **kwargs)
