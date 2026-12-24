from user.access_rights import register_permission

# ---------------------------------------------------------
# Define Scopes
# ---------------------------------------------------------

register_permission("totem.country.read", "Read Countries", is_public=True)
register_permission("totem.configuration.read", "Read Configuration Parameters", is_public=True)
register_permission("totem.configuration.update", "Update Configuration Parameters", is_public=True)
