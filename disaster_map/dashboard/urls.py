from django.urls import path
from . import views

urlpatterns = [
    path('', views.index, name='dashboard_index'),
    # PWA: the service worker must live at the root so its scope covers the whole site
    path('sw.js', views.service_worker, name='service_worker'),
    path('offline/', views.offline, name='offline'),
]