import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/features/landing/presentation/legal/legal_document_models.dart';
import 'package:aveli/features/landing/presentation/legal/legal_text.dart';

class LegalDocumentAuthority {
  const LegalDocumentAuthority({this.variants = _variants});

  final List<LegalDocumentVariant> variants;

  LegalDocumentLookup resolve({
    required LegalDocumentKind kind,
    required LegalPosture posture,
  }) {
    for (final variant in variants) {
      if (variant.kind == kind && variant.posture == posture) {
        return LegalDocumentLookup.resolved(variant);
      }
    }
    return LegalDocumentLookup.missing(
      MissingLegalDocumentVariant(kind: kind, posture: posture),
    );
  }

  bool hasVariant({
    required LegalDocumentKind kind,
    required LegalPosture posture,
  }) {
    return resolve(kind: kind, posture: posture).hasVariant;
  }
}

const legalDocumentAuthority = LegalDocumentAuthority();

final legalDocumentAuthorityProvider = Provider<LegalDocumentAuthority>((ref) {
  return legalDocumentAuthority;
});

const _variants = <LegalDocumentVariant>[
  LegalDocumentVariant(
    kind: LegalDocumentKind.privacy,
    posture: LegalPosture.iosFreeLearner,
    title: 'Integritetspolicy',
    updatedLabel: legalUpdatedLabel,
    supportEmail: legalSupportEmail,
    intro: privacyIntro,
    sections: privacySections,
  ),
  LegalDocumentVariant(
    kind: LegalDocumentKind.terms,
    posture: LegalPosture.iosFreeLearner,
    title: 'Villkor',
    updatedLabel: legalUpdatedLabel,
    supportEmail: legalSupportEmail,
    intro: termsIntro,
    sections: termsSections,
  ),
  LegalDocumentVariant(
    kind: LegalDocumentKind.dataDeletion,
    posture: LegalPosture.iosFreeLearner,
    title: 'Radera användardata',
    updatedLabel: legalUpdatedLabel,
    supportEmail: legalSupportEmail,
    intro: dataDeletionIntro,
    sections: dataDeletionSections,
  ),
  LegalDocumentVariant(
    kind: LegalDocumentKind.privacy,
    posture: LegalPosture.webCommerce,
    title: 'Integritetspolicy för Aveli',
    updatedLabel: webCommerceLegalUpdatedLabel,
    supportEmail: legalSupportEmail,
    intro: webCommercePrivacyIntro,
    sections: webCommercePrivacySections,
  ),
  LegalDocumentVariant(
    kind: LegalDocumentKind.terms,
    posture: LegalPosture.webCommerce,
    title: 'Användarvillkor för Aveli',
    updatedLabel: webCommerceTermsUpdatedLabel,
    supportEmail: legalSupportEmail,
    intro: webCommerceTermsIntro,
    sections: webCommerceTermsSections,
  ),
  LegalDocumentVariant(
    kind: LegalDocumentKind.dataDeletion,
    posture: LegalPosture.webCommerce,
    title: 'Instruktioner för radering av användardata i Aveli',
    updatedLabel: webCommerceLegalUpdatedLabel,
    supportEmail: legalSupportEmail,
    intro: webCommerceDataDeletionIntro,
    sections: webCommerceDataDeletionSections,
  ),
  LegalDocumentVariant(
    kind: LegalDocumentKind.privacy,
    posture: LegalPosture.nativeStoreKitCommerce,
    title: 'Integritetspolicy för Aveli StoreKit-medlemskap',
    updatedLabel: storeKitLegalUpdatedLabel,
    supportEmail: legalSupportEmail,
    intro: storeKitPrivacyIntro,
    sections: storeKitPrivacySections,
  ),
  LegalDocumentVariant(
    kind: LegalDocumentKind.terms,
    posture: LegalPosture.nativeStoreKitCommerce,
    title: 'Användarvillkor för Aveli StoreKit-medlemskap',
    updatedLabel: storeKitLegalUpdatedLabel,
    supportEmail: legalSupportEmail,
    intro: storeKitTermsIntro,
    sections: storeKitTermsSections,
  ),
  LegalDocumentVariant(
    kind: LegalDocumentKind.dataDeletion,
    posture: LegalPosture.nativeStoreKitCommerce,
    title: 'Radera användardata för Aveli StoreKit-medlemskap',
    updatedLabel: storeKitLegalUpdatedLabel,
    supportEmail: legalSupportEmail,
    intro: storeKitDataDeletionIntro,
    sections: storeKitDataDeletionSections,
  ),
];
