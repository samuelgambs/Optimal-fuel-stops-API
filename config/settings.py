"""
Django settings for fuel route API.
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY', 'dev-secret-change-in-production')

DEBUG = os.environ.get('DJANGO_DEBUG', '1') == '1'

ALLOWED_HOSTS = ['*']

INSTALLED_APPS = [
    'django.contrib.contenttypes',
    'django.contrib.staticfiles',
    'route',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.middleware.common.CommonMiddleware',
]

ROOT_URLCONF = 'config.urls'

WSGI_APPLICATION = 'config.wsgi.application'

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db.sqlite3',
    }
}

LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'UTC'
USE_I18N = True
USE_TZ = True

STATIC_URL = 'static/'
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# API limits
OSRM_BASE_URL = 'https://router.project-osrm.org'
CENSUS_GEOCODER_URL = 'https://geocoding.geo.census.gov/geocoder/locations/address'
CENSUS_BENCHMARK = 'Public_AR_Current'
VEHICLE_RANGE_MILES = 500
MPG = 10
MAX_GALLONS_PER_STOP = 50  # 500 miles / 10 mpg
STATION_SEARCH_RADIUS_MILES = 80  # max distance from route to consider a station
