from django.urls import path

from media import views as v

urlpatterns = [
    path("api/me", v.me),
    path("api/pair", v.pair),
    path("api/people", v.people),
    path("api/people/<int:person_id>", v.person),
    path("api/connected", v.connected),
    path("api/choose", v.choose),
    path("api/google", v.google_account),
    path("google/callback", v.google_callback),
    path("api/trips", v.trips),
    path("api/trips/<int:trip_id>", v.trip),
    path("api/trips/<int:trip_id>/import", v.start_import),
    path("api/trips/<int:trip_id>/media", v.media_list),
    path("api/trips/<int:trip_id>/groups/<int:group_id>", v.settle_group),
    path("api/trips/<int:trip_id>/finish", v.finish),
    path("api/trips/<int:trip_id>/upload", v.upload),
    path("api/trips/<int:trip_id>/undo", v.undo),
    path("api/trips/<int:trip_id>/space", v.space),
    path("api/trips/<int:trip_id>/trash", v.trash),
    path("api/trips/<int:trip_id>/cleanup", v.cleanup),
    path("api/votes", v.votes),
    path("api/media/<int:media_id>/vote", v.vote),
    path("api/media/rotate", v.rotate),
    path("api/media/<int:media_id>/rotate", v.rotate_neighbors),
    path("api/media/<int:media_id>/frame", v.frame),
    path("files/<int:media_id>/<slug:name>", v.serve),
]
