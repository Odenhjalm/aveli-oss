import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/features/offers/data/education_offer_facts.dart';

void main() {
  Map<String, Object?> facts(int months) => {
    'terms_version': 'education_package_v3',
    'education_duration_months': months,
    'included_membership_months': months,
    'education_membership_text': months == 12
        ? 'Ettårig utbildning. Medlemskap ingår.'
        : 'Utbildning i 9 månader. Medlemskap ingår.',
    'existing_member_text':
        '$months månader läggs till efter din befintliga medlemstid.',
    'new_member_text': 'Engångsköp. Inget löpande abonnemang startas.',
  };
  for (final months in [9, 12]) {
    test('preview preserves server prices and $months month facts', () {
      final value = EducationOfferPreview.fromResponse({
        'preview_hash': 'a' * 64,
        'price_text': 'Paketpris: 3 990 kr.',
        'comparison_text': 'Du sparar 1 010 kr.',
        'facts': facts(months),
      });
      expect(value.facts!.months, months);
      expect(value.priceText, 'Paketpris: 3 990 kr.');
      expect(value.comparisonText, 'Du sparar 1 010 kr.');
      expect(value.facts!.existingMemberText, startsWith('$months månader'));
    });
  }
  test(
    'unknown or contradictory terms never become a silent annual default',
    () {
      for (final changes in [
        {'terms_version': 'future_version'},
        {'included_membership_months': 9},
        {'education_duration_months': 365},
        {'education_membership_text': ''},
      ]) {
        expect(
          () =>
              EducationOfferFacts.maybeFromResponse({...facts(12), ...changes}),
          throwsFormatException,
        );
      }
      expect(EducationOfferFacts.maybeFromResponse({}), isNull);
    },
  );
}
