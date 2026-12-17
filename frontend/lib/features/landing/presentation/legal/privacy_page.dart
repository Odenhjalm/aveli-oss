import 'package:flutter/material.dart';

import 'package:aveli/features/landing/presentation/legal/legal_document_models.dart';
import 'package:aveli/features/landing/presentation/legal/legal_document_route_page.dart';

class PrivacyPage extends StatelessWidget {
  const PrivacyPage({super.key});

  @override
  Widget build(BuildContext context) {
    return const LegalDocumentRoutePage(kind: LegalDocumentKind.privacy);
  }
}
