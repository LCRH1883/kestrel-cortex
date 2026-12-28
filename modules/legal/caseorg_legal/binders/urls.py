"""API routes for the binders app, mounted under /api/ by config/urls.py."""

from django.urls import path

from . import api, api_chat_collection, api_chat_exhibit, api_evidence_emails

P = "proceedings/<slug:code>/"

urlpatterns = [
    path(P + "binders", api.binders),
    path(P + "binders/resolve", api.resolve),
    path(P + "binders/<int:binder_id>/editions", api.binder_editions),
    path(P + "binder-editions/<int:edition_id>", api.edition_detail),
    path(P + "binder-editions/<int:edition_id>/leaves", api.edition_leaves),
    path(P + "binder-editions/<int:edition_id>/place-emails", api_evidence_emails.place_emails),
    path(P + "binder-editions/<int:edition_id>/place-family", api.edition_place_family),
    path(P + "binder-editions/<int:edition_id>/leaves/<int:leaf_id>", api.edition_leaf_delete),
    path(P + "binder-editions/<int:edition_id>/freeze", api.edition_freeze),
    path(P + "binder-editions/<int:edition_id>/manifest", api.edition_manifest),
    path(P + "binder-editions/<int:edition_id>/index", api.edition_index),
    path(P + "binder-editions/<int:edition_id>/export", api.edition_export),
    path(P + "binder-locations", api.binder_locations),
    path(P + "aliases", api.aliases),
    path(P + "aliases/<int:alias_id>", api.alias_delete),
    path(P + "exhibits", api.exhibits),
    path(P + "chat-exhibits/collection", api_chat_collection.chat_collection),
    path(P + "chat-exhibits", api_chat_exhibit.chat_exhibits),
    path(P + "chat-exhibits/of/<str:label>", api_chat_exhibit.chat_exhibits_of),
]
