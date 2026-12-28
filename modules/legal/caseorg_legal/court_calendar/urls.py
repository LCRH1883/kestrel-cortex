from django.urls import path

from . import api, api_deadlines

urlpatterns = [
    path("calendar/accounts", api.calendar_accounts),
    path("calendar/accounts/<int:account_id>", api.calendar_account_detail),
    path("calendar/accounts/<int:account_id>/test", api.calendar_account_test),
    path("calendar/accounts/<int:account_id>/calendars", api.calendar_account_calendars),
    path("calendar/accounts/<int:account_id>/sync-all", api.calendar_account_sync_all),
    path("calendar/export.ics", api.all_proceedings_calendar_ics),
    path("proceedings/<slug:code>/court-dates", api.court_dates),
    path("proceedings/<slug:code>/court-ahead", api.court_ahead),
    path("proceedings/<slug:code>/court-dates/<int:date_id>", api.court_date_detail),
    path("proceedings/<slug:code>/court-dates/find", api_deadlines.find_deadlines),
    path("proceedings/<slug:code>/calendar/target", api.proceeding_calendar_target),
    path("proceedings/<slug:code>/calendar/preview", api.proceeding_calendar_preview),
    path("proceedings/<slug:code>/calendar/sync", api.proceeding_calendar_sync),
    path("proceedings/<slug:code>/calendar/export.ics", api.proceeding_calendar_ics),
]
