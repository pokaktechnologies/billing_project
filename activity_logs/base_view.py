# core/base_view.py

from rest_framework.views import APIView
from rest_framework.generics import GenericAPIView
from rest_framework.viewsets import ModelViewSet
from .utils import set_current_user


class _CurrentUserMixin:
    def dispatch(self, request, *args, **kwargs):
        try:
            return super().dispatch(request, *args, **kwargs)
        finally:
            set_current_user(None)

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)

        if request.user and request.user.is_authenticated:
            set_current_user(request.user)


class BaseAPIView(_CurrentUserMixin, APIView):
    pass


class BaseGenericAPIView(_CurrentUserMixin, GenericAPIView):
    pass


class BaseModelViewSet(_CurrentUserMixin, ModelViewSet):
    pass