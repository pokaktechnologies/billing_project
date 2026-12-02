import base64

from rest_framework import serializers

from certificates.models import CertificateRecord, CertificateSignatory
from .signatory import CertificateSignatorySerializer


class CertificateRecordSerializer(serializers.ModelSerializer):
    signatories = CertificateSignatorySerializer(many=True, required=False)
    application_number = serializers.SerializerMethodField()

    class Meta:
        model = CertificateRecord
        fields = '__all__'
        read_only_fields = ['id', 'issue_date', 'created_at', 'updated_at', 'application_number']

    def get_application_number(self, obj):
        if not obj.user:
            return None

        student = getattr(obj.user, 'student_profile', None)
        if student:
            return student.student_id

        return None

    def create(self, validated_data):
        signatories_data = validated_data.pop('signatories', [])
        certificate = CertificateRecord.objects.create(**validated_data)
        for sig_data in signatories_data:
            CertificateSignatory.objects.create(certificate=certificate, **sig_data)
        return certificate

    def update(self, instance, validated_data):
        signatories_data = validated_data.pop('signatories', None)

        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()

        if signatories_data is not None:
            instance.signatories.all().delete()
            for sig_data in signatories_data:
                CertificateSignatory.objects.create(certificate=instance, **sig_data)

        return instance

    def validate(self, data):
        certificate_type = data.get('certificate_type')
        user = data.get('user')

        no_user_types = ['Webinar', 'Internship College']
        if certificate_type not in no_user_types and certificate_type != 'Job Training':
            if user is None:
                raise serializers.ValidationError(
                    {"user": "User is required for this certificate type."}
                )

        # Job Training — optional, Webinar & Internship College — not needed
        return data


class CertificateSendSerializer(serializers.Serializer):
    email = serializers.EmailField(required=False, allow_blank=False)
    subject = serializers.CharField(max_length=255, required=False, allow_blank=True)
    message = serializers.CharField(required=False, allow_blank=True)
    pdf = serializers.FileField(required=False)
    pdf_data = serializers.CharField(required=False, allow_blank=False)

    def validate(self, attrs):
        pdf = attrs.get("pdf")
        pdf_data = attrs.get("pdf_data")

        if not pdf and not pdf_data:
            raise serializers.ValidationError(
                "Either 'pdf' file or 'pdf_data' (base64) is required."
            )

        if pdf_data:
            raw = pdf_data.split(",", 1)[1] if "," in pdf_data else pdf_data
            try:
                attrs["pdf_bytes"] = base64.b64decode(raw, validate=True)
            except Exception:
                raise serializers.ValidationError(
                    {"pdf_data": "Invalid base64-encoded PDF data."}
                )
        else:
            attrs["pdf_bytes"] = pdf.read()

        return attrs
