class EducationOfferFacts {
  const EducationOfferFacts({
    required this.months,
    required this.educationText,
    required this.existingMemberText,
    required this.newMemberText,
  });
  final int months;
  final String educationText;
  final String existingMemberText;
  final String newMemberText;

  static EducationOfferFacts? maybeFromResponse(Object? value) {
    if (value is! Map) {
      throw const FormatException('Utbildningsvillkoren saknas.');
    }
    if (value['terms_version'] == null) {
      if (value['education_duration_months'] != null ||
          value['included_membership_months'] != null) {
        throw const FormatException(
          'Utbildningsvillkoren kunde inte verifieras.',
        );
      }
      return null;
    }
    final months = value['education_duration_months'];
    if (value['terms_version'] != 'education_package_v3' ||
        months is! int ||
        !{9, 12}.contains(months) ||
        value['included_membership_months'] != months) {
      throw const FormatException(
        'Utbildningsvillkoren kunde inte verifieras.',
      );
    }
    String text(String key) {
      final text = value[key];
      if (text is! String || text.trim().isEmpty) {
        throw const FormatException('Utbildningsvillkoren är ofullständiga.');
      }
      return text;
    }

    return EducationOfferFacts(
      months: months,
      educationText: text('education_membership_text'),
      existingMemberText: text('existing_member_text'),
      newMemberText: text('new_member_text'),
    );
  }
}

class EducationOfferPreview {
  const EducationOfferPreview({
    required this.hash,
    required this.priceText,
    required this.comparisonText,
    required this.facts,
  });
  final String hash;
  final String priceText;
  final String? comparisonText;
  final EducationOfferFacts? facts;
  factory EducationOfferPreview.fromResponse(Object? value) {
    if (value is! Map ||
        value['preview_hash'] is! String ||
        !RegExp(r'^[0-9a-f]{64}$').hasMatch(value['preview_hash'] as String) ||
        value['price_text'] is! String ||
        (value['price_text'] as String).trim().isEmpty ||
        (value['comparison_text'] != null &&
            value['comparison_text'] is! String)) {
      throw const FormatException('Förhandsvisningen kunde inte verifieras.');
    }
    return EducationOfferPreview(
      hash: value['preview_hash'] as String,
      priceText: value['price_text'] as String,
      comparisonText: value['comparison_text'] as String?,
      facts: EducationOfferFacts.maybeFromResponse(value['facts']),
    );
  }
}
