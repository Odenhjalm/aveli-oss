import 'package:flutter/foundation.dart';

import 'package:aveli/features/assessments/data/assessment_models.dart'
    show SurfaceTextBundle, rejectForbiddenAssessmentFields;
import 'package:aveli/features/assessments/data/assessment_presentation.dart';


Object? _requiredField(Object? payload, String fieldName) {
  switch (payload) {
    case final Map data when data.containsKey(fieldName):
      return data[fieldName];
    case final Map _:
      throw StateError('Missing required field: $fieldName');
    default:
      throw StateError('Invalid payload for $fieldName');
  }
}

Object? _optionalField(Object? payload, String fieldName) {
  switch (payload) {
    case final Map data when data.containsKey(fieldName):
      return data[fieldName];
    case final Map _:
      return null;
    default:
      throw StateError('Invalid payload for $fieldName');
  }
}

String _requireString(Object? value, String fieldName) {
  switch (value) {
    case final String text when text.trim().isNotEmpty:
      return text;
    default:
      throw StateError('Invalid field type for $fieldName');
  }
}

String? _optionalString(Object? value, String fieldName) {
  switch (value) {
    case null:
      return null;
    case final String text:
      return text;
    default:
      throw StateError('Invalid field type for $fieldName');
  }
}

int _requireInt(Object? value, String fieldName) {
  switch (value) {
    case final int number:
      return number;
    default:
      throw StateError('Invalid field type for $fieldName');
  }
}

DateTime _requireDateTime(Object? value, String fieldName) {
  return DateTime.parse(_requireString(value, fieldName));
}

DateTime? _optionalDateTime(Object? value, String fieldName) {
  final raw = _optionalString(value, fieldName);
  return raw == null ? null : DateTime.parse(raw);
}

const Set<String> credentialVerificationForbiddenFields = <String>{
  'email',
  'user_id',
  'holder_user_id',
  'membership',
  'enrollment_source_provenance',
  'deletion_state',
};

abstract final class CredentialVerifyTextIds {
  static const String bundleId = 'credential.verify.v1';

  static const String title = 'credential.verify.title';
  static const String valid = 'credential.verify.valid';
  static const String revoked = 'credential.verify.revoked';
  static const String notFound = 'credential.verify.not_found';
  static const String family = 'credential.verify.family';
  static const String issued = 'credential.verify.issued';
  static const String holder = 'credential.verify.holder';
  static const String statusValid = 'credential.verify.status_valid';
}

void _validateCatalogIdentity(SurfaceTextBundle text) {
  final catalog = text.identities[CredentialVerifyTextIds.bundleId];
  if (catalog == null ||
      catalog.locale != 'sv-SE' ||
      catalog.version.trim().isEmpty ||
      catalog.hash.trim().isEmpty) {
    throw StateError('Missing verification catalog identity');
  }
}

@immutable
class CredentialVerificationAnswer {
  const CredentialVerificationAnswer({
    required this.credentialNumber,
    required this.title,
    required this.courseFamilyId,
    required this.courseFamilyName,
    required this.issuedAt,
    required this.issuedByAuthority,
    required this.assessmentVersion,
    required this.status,
    required this.revokedAt,
    required this.holderName,
    required this.text,
    this.presentation = SurfacePresentation.empty,
  });

  final String credentialNumber;
  final String title;
  final String courseFamilyId;
  final String? courseFamilyName;
  final DateTime issuedAt;
  final String issuedByAuthority;
  final int assessmentVersion;
  final String status;
  final DateTime? revokedAt;
  final String? holderName;
  final SurfaceTextBundle text;
  final SurfacePresentation presentation;

  bool get isRevoked => status == 'revoked';

  void validatePresentation() {
    _validateCatalogIdentity(text);
    if (!RegExp(r'^AV-[0-9]{4}-[0-9]{6}$').hasMatch(credentialNumber) ||
        title.trim().isEmpty ||
        courseFamilyId.trim().isEmpty ||
        issuedByAuthority != 'aveli' ||
        assessmentVersion <= 0 ||
        (status != 'active' && status != 'revoked') ||
        (holderName != null && holderName!.trim().isEmpty) ||
        (courseFamilyName != null && courseFamilyName!.trim().isEmpty)) {
      throw StateError('Incomplete original credential verification');
    }
    for (final id in [
      CredentialVerifyTextIds.title,
      if (isRevoked) CredentialVerifyTextIds.revoked,
      if (!isRevoked) CredentialVerifyTextIds.valid,
      if (!isRevoked) CredentialVerifyTextIds.statusValid,
    ]) {
      final value = text.text(id);
      if (value.trim().isEmpty || RegExp(r'\{[^{}]+\}').hasMatch(value)) {
        throw StateError('Missing completed verification catalog text');
      }
    }
    presentation.text('issued');
    for (final field in {
      'holder': holderName,
      'family': courseFamilyName,
    }.entries) {
      if (field.value != null) {
        presentation.text(field.key);
      } else if (presentation.optional(field.key) != null) {
        throw StateError(
          'Verification presentation exposes an absent authorized fact',
        );
      }
    }
  }

  factory CredentialVerificationAnswer.fromResponse(Object? payload) {
    rejectForbiddenAssessmentFields(
      payload,
      credentialVerificationForbiddenFields,
      'credential verification',
    );
    final holderName = _optionalString(
      _requiredField(payload, 'holder_name'),
      'holder_name',
    );
    final familyName = _optionalString(
      _requiredField(payload, 'course_family_name'),
      'course_family_name',
    );
    final presentation = SurfacePresentation.fromResponse(
      _requiredField(payload, 'presentation'),
      requiredFields: {
        'issued',
        if (holderName != null) 'holder',
        if (familyName != null) 'family',
      },
    );
    if ((holderName == null && presentation.optional('holder') != null) ||
        (familyName == null && presentation.optional('family') != null)) {
      throw StateError(
        'Verification presentation exposes an absent authorized fact',
      );
    }
    final answer = CredentialVerificationAnswer(
      credentialNumber: _requireString(
        _requiredField(payload, 'credential_number'),
        'credential_number',
      ),
      title: _requireString(_requiredField(payload, 'title'), 'title'),
      courseFamilyId: _requireString(
        _requiredField(payload, 'course_family_id'),
        'course_family_id',
      ),
      courseFamilyName: _optionalString(
        _requiredField(payload, 'course_family_name'),
        'course_family_name',
      ),
      issuedAt: _requireDateTime(
        _requiredField(payload, 'issued_at'),
        'issued_at',
      ),
      issuedByAuthority: _requireString(
        _requiredField(payload, 'issued_by_authority'),
        'issued_by_authority',
      ),
      assessmentVersion: _requireInt(
        _requiredField(payload, 'assessment_version'),
        'assessment_version',
      ),
      status: _requireString(_requiredField(payload, 'status'), 'status'),
      revokedAt: _optionalDateTime(
        _requiredField(payload, 'revoked_at'),
        'revoked_at',
      ),
      holderName: _optionalString(
        _requiredField(payload, 'holder_name'),
        'holder_name',
      ),
      text: SurfaceTextBundle.parseRequired(
        _optionalField(payload, 'text_bundles'),
        bundleIds: const <String>{CredentialVerifyTextIds.bundleId},
      ),
      presentation: presentation,
    );
    answer.validatePresentation();
    return answer;
  }
}

class CredentialVerificationNotFound implements Exception {
  const CredentialVerificationNotFound({
    required this.message,
    required this.text,
  });

  final String message;
  final SurfaceTextBundle text;

  factory CredentialVerificationNotFound.fromResponse(Object? payload) {
    if (payload is! Map ||
        payload.keys.toSet().difference({
          'detail',
          'text_bundles',
        }).isNotEmpty) {
      throw StateError('Non-neutral verification not-found payload');
    }
    final detail = payload['detail'];
    final bundles = payload['text_bundles'];
    if (detail is! Map ||
        detail['code'] != 'credential_not_found' ||
        detail.keys.toSet().difference({'code', 'message'}).isNotEmpty ||
        bundles is! List ||
        bundles.length != 1) {
      throw StateError('Invalid neutral verification not-found response');
    }
    final bundle = bundles.single;
    if (bundle is! Map ||
        bundle['bundle_id'] != CredentialVerifyTextIds.bundleId ||
        bundle['texts'] is! Map ||
        (bundle['texts'] as Map).length != 1 ||
        !(bundle['texts'] as Map).containsKey(
          CredentialVerifyTextIds.notFound,
        )) {
      throw StateError('Verification not-found catalog is not neutral');
    }
    final text = SurfaceTextBundle.parseRequired(
      bundles,
      bundleIds: const {CredentialVerifyTextIds.bundleId},
    );
    final message = text.text(CredentialVerifyTextIds.notFound);
    _validateCatalogIdentity(text);
    if (message != detail['message'] ||
        message.trim().isEmpty ||
        RegExp(r'\{[^{}]+\}').hasMatch(message)) {
      throw StateError(
        'Verification not-found message does not match its catalog',
      );
    }
    return CredentialVerificationNotFound(message: message, text: text);
  }
}
