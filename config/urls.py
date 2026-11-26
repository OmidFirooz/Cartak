from django.contrib import admin
from django.conf import settings
from django.urls import include, path

urlpatterns = [
    path(settings.ADMIN_PATH + '/', admin.site.urls),
    path('', include('shop.urls')),
]
