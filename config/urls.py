from django.urls import path
from route.views import route_plan

urlpatterns = [
    path('api/route/', route_plan),
]
