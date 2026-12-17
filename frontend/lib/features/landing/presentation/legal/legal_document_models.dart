import 'package:flutter/foundation.dart';

enum LegalDocumentKind { privacy, terms, dataDeletion }

enum LegalPosture { iosFreeLearner, webCommerce, nativeStoreKitCommerce }

@immutable
class LegalDocumentSection {
  const LegalDocumentSection({required this.title, required this.body});

  final String title;
  final String body;
}

@immutable
class LegalDocumentVariant {
  const LegalDocumentVariant({
    required this.kind,
    required this.posture,
    required this.title,
    required this.updatedLabel,
    required this.supportEmail,
    required this.intro,
    required this.sections,
  });

  final LegalDocumentKind kind;
  final LegalPosture posture;
  final String title;
  final String updatedLabel;
  final String supportEmail;
  final String intro;
  final List<LegalDocumentSection> sections;
}

@immutable
class MissingLegalDocumentVariant {
  const MissingLegalDocumentVariant({
    required this.kind,
    required this.posture,
  });

  final LegalDocumentKind kind;
  final LegalPosture posture;
}

@immutable
class LegalDocumentLookup {
  const LegalDocumentLookup.resolved(LegalDocumentVariant this.variant)
    : missing = null;

  const LegalDocumentLookup.missing(MissingLegalDocumentVariant this.missing)
    : variant = null;

  final LegalDocumentVariant? variant;
  final MissingLegalDocumentVariant? missing;

  bool get hasVariant => variant != null;
}
