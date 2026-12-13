from django.urls import path

from . import pwa, refuels, reports, views
from .kinds import JOB, REFUELLING

urlpatterns = [
    # Zpracování is the landing page — it is what a worker opens the app to do,
    # and it is where LOGIN_REDIRECT_URL and the header logo point.
    path('', views.entry_create, {'kind': JOB}, name='transform_create'),
    # Tankování: a refuelling is its own entry, not part of a job.
    path('refuel/', views.entry_create, {'kind': REFUELLING}, name='refuel_create'),
    path('machines/', reports.machine_dashboard, name='machine_dashboard'),
    path('materials/', reports.material_dashboard, name='material_dashboard'),
    path('hours/', reports.time_worked, name='time_worked'),
    # The summary table of each of those three as a CSV. Same querystring as the
    # page, so a download is whatever was on screen; each is gated exactly like
    # the page it belongs to.
    path('machines/export/', reports.machine_dashboard_export, name='machine_dashboard_export'),
    # Stroje's second summary table, the fuel one, downloads on its own terms.
    path('machines/fuel/export/', reports.machine_refuel_export, name='machine_refuel_export'),
    path('materials/export/', reports.material_dashboard_export, name='material_dashboard_export'),
    path('hours/export/', reports.time_worked_export, name='time_worked_export'),
    # The row-level downloads: Souhrn's jobs, Materiál's line items and Stroje's
    # usage rows and fill-ups, each the whole filtered set rather than the page on screen.
    path('materials/detail/export/', reports.material_detail_export, name='material_detail_export'),
    path('hours/detail/export/', reports.time_worked_detail_export, name='time_worked_detail_export'),
    path(
        'machines/detail/export/',
        reports.machine_usage_detail_export,
        name='machine_usage_detail_export',
    ),
    path(
        'machines/fuel/detail/export/',
        reports.machine_refuel_detail_export,
        name='machine_refuel_detail_export',
    ),
    # MEDIA_URL. Uploaded job photos are served by Django behind the same gate
    # as the jobs themselves — never by the proxy, which would put them on the
    # internet the way /static/ is. `path` converter, so the stored
    # job_photos/<year>/<month>/<name> reaches the view in one piece.
    path('media/<path:path>', views.protected_media, name='protected_media'),
    # Installing the app on a phone as VyrobaPK (workorders/pwa.py). Public, and
    # the worker has to sit at the root: it only controls pages at or below its
    # own URL, so under /static/ it would control nothing.
    path('manifest.webmanifest', pwa.manifest, name='web_manifest'),
    path('sw.js', pwa.service_worker, name='service_worker'),
    path('offline/', pwa.offline, name='offline'),
    # Manager review of recorded jobs. Every view behind these is gated by
    # role_required, not just hidden from the nav.
    path('jobs/', views.job_dashboard, name='job_dashboard'),
    path('jobs/<int:pk>/', views.job_detail, name='job_detail'),
    path('jobs/<int:pk>/fotky/<int:number>/', views.job_photo, name='job_photo'),
    path('jobs/<int:pk>/upravit/', views.entry_edit, {'kind': JOB}, name='job_edit'),
    path('jobs/<int:pk>/schvalit/', views.entry_approve, {'kind': JOB}, name='job_approve'),
    path('jobs/<int:pk>/smazat/', views.job_delete, name='job_delete'),
    # Manager review of refuellings, mirroring the job pages above.
    path('refuels/', refuels.refuel_dashboard, name='refuel_dashboard'),
    path('refuels/<int:pk>/', refuels.refuel_detail, name='refuel_detail'),
    path('refuels/<int:pk>/upravit/', views.entry_edit, {'kind': REFUELLING}, name='refuel_edit'),
    path('refuels/<int:pk>/schvalit/', views.entry_approve, {'kind': REFUELLING}, name='refuel_approve'),
    path('refuels/<int:pk>/smazat/', refuels.refuel_delete, name='refuel_delete'),
]
