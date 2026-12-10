from django.contrib.auth.views import LogoutView
from django.urls import include, path

from . import views, inventory

urlpatterns = [
    path('api/mobile/v1/', include('shop.mobile_api')),
    path('service-worker.js', views.service_worker, name='service_worker'),
    path('', views.home, name='home'),
    path('language/', views.set_language, name='set_language'),
    path('order/', views.order_create, name='order_create'),
    path('o/<str:code>/', views.order_detail, name='order'),
    path('o/<str:code>/status.json', views.order_status, name='order_status'),
    path('o/<str:code>/retry/', views.order_retry, name='order_retry'),
    path('mock-pay/<str:code>/', views.mock_pay, name='mock_pay'),
    path('webhooks/hesabpay/', views.webhook, name='webhook'),
    path('healthz', views.health),
    path('manage/login/', views.ManageLogin.as_view(), name='manage_login'),
    path('manage/logout/', LogoutView.as_view(next_page='/manage/login/'), name='manage_logout'),
    path('manage/', views.dashboard, name='manage'),
    path('manage/orders/', views.orders, name='manage_orders'),
    path('manage/orders/<int:pk>/', views.order_manage, name='manage_order'),
    path('manage/stock/', inventory.cards, name='manage_stock'),
    path('manage/import/', inventory.batch_edit, name='manage_import'),
    path('manage/batches/', inventory.batches, name='manage_batches'),
    path('manage/batches/<int:pk>/', inventory.batch_edit, name='manage_batch_edit'),
    path('manage/cards/<int:pk>/', inventory.card_edit, name='manage_card_edit'),
    path('manage/cards/<int:pk>/view/', inventory.card_detail, name='manage_card_detail'),
    path('manage/manual-sales/', views.manual_sales, name='manage_manual_sales'),
    path('manage/manual-sales/<int:card_id>/', views.manual_sale, name='manage_manual_sale'),
    path('manage/payments/', views.provider_payments, name='manage_payments'),
    path('manage/isps/', views.manage_isps, name='manage_isps'),
    path('manage/isps/<int:pk>/', views.isp_detail, name='manage_isp_detail'),
    path('manage/settings/', views.manage_settings, name='manage_settings'),
]
