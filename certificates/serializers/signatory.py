from rest_framework import serializers

from certificates.models import CertificateSignatory, SignatoryPerson


class SignatoryPersonSerializer(serializers.ModelSerializer):
    class Meta:
        model = SignatoryPerson
        fields = ['id', 'name', 'designation', 'signature', 'is_active']


class CertificateSignatorySerializer(serializers.ModelSerializer):
    signatory_detail = SignatoryPersonSerializer(source='signatory', read_only=True)

    class Meta:
        model = CertificateSignatory
        fields = ['id', 'signatory', 'signatory_detail', 'order']
