from django.urls import path

from apps.core import views

app_name = "core"
urlpatterns = [
    path("", views.home, name="home"),
    path("branches/<uuid:branch_id>/", views.branch_detail, name="branch"),
    path("branches/<uuid:branch_id>/users/", views.add_user, name="add_user"),
    path("branches/<uuid:branch_id>/consultants/", views.invite, name="invite"),
    path("branches/<uuid:branch_id>/roles/", views.grant, name="grant_role"),
    path(
        "branches/<uuid:branch_id>/members/<uuid:member_id>/<str:action>/",
        views.member_action,
        name="member_action",
    ),
]
