"""Pluggable YouTube Music auth/transport backends.

Each backend implements the same small surface (search / list playlists / list
tracks / add items). The active one is chosen by the `ytm_auth_mode` setting:
cookie_manual | cookie_auto | oauth | hybrid.
"""
