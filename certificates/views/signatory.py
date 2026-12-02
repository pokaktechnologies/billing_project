from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from certificates.models import SignatoryPerson
from certificates.serializers import SignatoryPersonSerializer


class SignatoryPersonListCreateAPIView(APIView):
    """
    GET  /certificate/signatories/   -> list all active
    POST /certificate/signatories/   -> create new
    """

    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get(self, request):
        signatories = SignatoryPerson.objects.filter(is_active=True)
        serializer = SignatoryPersonSerializer(signatories, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    def post(self, request):
        serializer = SignatoryPersonSerializer(data=request.data)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class SignatoryPersonDetailAPIView(APIView):
    """
    GET    /certificate/signatories/<id>/  -> retrieve
    PUT    /certificate/signatories/<id>/  -> update
    DELETE /certificate/signatories/<id>/  -> soft delete (is_active=False)
    """

    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get_object(self, pk):
        return get_object_or_404(SignatoryPerson, pk=pk)

    def get(self, request, pk):
        signatory = self.get_object(pk)
        serializer = SignatoryPersonSerializer(signatory)
        return Response(serializer.data, status=status.HTTP_200_OK)

    def put(self, request, pk):
        signatory = self.get_object(pk)
        serializer = SignatoryPersonSerializer(
            signatory, data=request.data, partial=True
        )
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data, status=status.HTTP_200_OK)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    def delete(self, request, pk):
        signatory = self.get_object(pk)
        signatory.is_active = False  # soft delete
        signatory.save()
        return Response(
            {"message": "Signatory deactivated successfully."},
            status=status.HTTP_200_OK,
        )
