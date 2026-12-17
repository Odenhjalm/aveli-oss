import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/features/landing/presentation/legal/legal_document_authority.dart';
import 'package:aveli/features/landing/presentation/legal/legal_document_models.dart';
import 'package:aveli/features/landing/presentation/legal/legal_document_page.dart';
import 'package:aveli/features/landing/presentation/legal/legal_posture_resolver.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';

class LegalDocumentRoutePage extends ConsumerWidget {
  const LegalDocumentRoutePage({super.key, required this.kind});

  final LegalDocumentKind kind;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final posture = ref.watch(legalPostureProvider);
    final authority = ref.watch(legalDocumentAuthorityProvider);
    final lookup = authority.resolve(kind: kind, posture: posture);
    final document = lookup.variant;
    if (document != null) {
      return LegalDocumentPage(document: document);
    }
    return LegalDocumentMissingVariantPage(
      missing: lookup.missing!,
      title: _titleForKind(kind),
    );
  }
}

class LegalDocumentMissingVariantPage extends StatelessWidget {
  const LegalDocumentMissingVariantPage({
    super.key,
    required this.missing,
    required this.title,
  });

  final MissingLegalDocumentVariant missing;
  final String title;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return AppScaffold(
      title: title,
      useBasePage: false,
      neutralBackground: true,
      showHomeAction: false,
      body: Center(
        child: Text(
          key: const ValueKey('legal-document-missing-variant'),
          'Legal document variant is not configured for ${missing.posture.name}.',
          style: theme.textTheme.bodyLarge,
          textAlign: TextAlign.center,
        ),
      ),
    );
  }
}

String _titleForKind(LegalDocumentKind kind) {
  switch (kind) {
    case LegalDocumentKind.privacy:
      return 'Integritetspolicy';
    case LegalDocumentKind.terms:
      return 'Villkor';
    case LegalDocumentKind.dataDeletion:
      return 'Radera användardata';
  }
}
