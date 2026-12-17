import 'package:flutter/material.dart';
import 'package:aveli/features/assessments/presentation/assessment_button_style.dart';

import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/shared/widgets/glass_card.dart';

abstract final class CredentialIssuedTextIds {
  static const String title = 'credential.issued.title';
  static const String number = 'credential.issued.number';
  static const String issuedBy = 'credential.issued.issued_by';
  static const String examiner = 'credential.issued.examiner';
  static const String profileHint = 'credential.issued.profile_hint';
  static const String cta = 'credential.issued.cta';
  static const String back = 'credential.issued.back';
}

class DiplomaIssuedView extends StatelessWidget {
  const DiplomaIssuedView({
    super.key,
    required this.result,
    required this.text,
    required this.onSeeProfile,
    this.onBack,
  }) : _credential = null;

  const DiplomaIssuedView.credential({
    super.key,
    required CredentialSummary credential,
    required this.text,
    required this.onSeeProfile,
    this.onBack,
  }) : result = null,
       _credential = credential;

  final DiplomaResult? result;
  final CredentialSummary? _credential;
  final SurfaceTextBundle text;
  final VoidCallback onSeeProfile;
  final VoidCallback? onBack;

  static bool hasOriginalCredential(DiplomaResult result) {
    return result.passed && _hasOriginal(result.credential, result.text);
  }

  static bool _hasOriginal(CredentialSummary? c, SurfaceTextBundle text) =>
      c != null &&
      !text.isEmpty &&
      c.credentialId.trim().isNotEmpty &&
      c.credentialNumber.trim().isNotEmpty &&
      c.title.trim().isNotEmpty &&
      c.examinerSignatureName.trim().isNotEmpty &&
      c.issuedByAuthority == 'aveli' &&
      (c.assessmentVersion ?? 0) > 0;

  static bool applies(AssessmentResult result) {
    if (result is! DiplomaResult || !hasOriginalCredential(result)) {
      return false;
    }
    return _activePresentation(result.credential!, result.text);
  }

  static bool _activePresentation(
    CredentialSummary c,
    SurfaceTextBundle text,
  ) =>
      c.status == 'active' &&
      [
        'title',
        'number',
        'issued_by',
        'examiner',
        'profile_hint',
      ].every((field) => c.presentation.optional(field) != null) &&
      (!c.profileActionAvailable || text.has(CredentialIssuedTextIds.cta));

  @override
  Widget build(BuildContext context) {
    final credential = result?.credential ?? _credential;
    if (!_hasOriginal(credential, text) ||
        credential == null ||
        !_activePresentation(credential, text) ||
        (result != null && !result!.passed)) {
      throw StateError('Issued diploma requires its credential and catalog');
    }
    final t = Theme.of(context).textTheme;
    return GlassCard(
      opacity: 1,
      key: const ValueKey<String>('diploma-issued'),
      padding: const EdgeInsets.all(24),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            credential.presentation.text('title'),
            key: const ValueKey<String>('diploma-issued-title'),
            style: t.headlineSmall?.copyWith(fontWeight: FontWeight.w800),
          ),
          const SizedBox(height: 16),
          Text(
            credential.presentation.text('number'),
            key: const ValueKey<String>('diploma-issued-number'),
            style: t.bodyLarge,
          ),
          Text(
            credential.presentation.text('issued_by'),
            key: const ValueKey<String>('diploma-issued-by'),
            style: t.bodyMedium,
          ),
          Text(
            credential.presentation.text('examiner'),
            key: const ValueKey<String>('diploma-issued-examiner'),
            style: t.bodyMedium,
          ),
          const SizedBox(height: 12),
          Text(
            credential.presentation.text('profile_hint'),
            style: t.bodySmall,
          ),
          const SizedBox(height: 16),
          if (credential.profileActionAvailable)
            FilledButton(
              style: assessmentFilledButtonStyle(),
              key: const ValueKey<String>('diploma-issued-cta'),
              onPressed: onSeeProfile,
              child: Text(text.text(CredentialIssuedTextIds.cta)),
            )
          else if (onBack != null)
            FilledButton(
              style: assessmentFilledButtonStyle(),
              key: const ValueKey<String>('diploma-issued-back'),
              onPressed: onBack,
              child: Text(text.text(CredentialIssuedTextIds.back)),
            ),
        ],
      ),
    );
  }
}
