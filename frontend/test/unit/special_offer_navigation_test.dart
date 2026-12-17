import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/offers/navigation/special_offer_navigation.dart';

void main() {
  group('Special Offer authority context', () {
    test('parses all backend authority fields from Home target', () {
      final context = SpecialOfferAuthorityContext.fromTarget(const {
        'eligibility_id': 'eligibility-1',
        'source_authority': 'intro_transition_milestone',
        'course_group_id': 'family-1',
        'premium_offer_family_binding_id': 'binding-1',
        'special_offer_id': 'offer-1',
      });

      expect(context.eligibilityId, 'eligibility-1');
      expect(context.sourceAuthority, 'intro_transition_milestone');
      expect(context.courseGroupId, 'family-1');
      expect(context.premiumOfferFamilyBindingId, 'binding-1');
      expect(context.specialOfferId, 'offer-1');
    });

    test('fails closed when any authority field is missing', () {
      final context = SpecialOfferAuthorityContext.maybeFromTarget(const {
        'eligibility_id': 'eligibility-1',
        'source_authority': 'intro_transition_milestone',
        'course_group_id': 'family-1',
        'special_offer_id': 'offer-1',
      });

      expect(context, isNull);
    });

    test('route args preserve authority unchanged', () {
      const context = SpecialOfferAuthorityContext(
        eligibilityId: 'eligibility-1',
        sourceAuthority: 'intro_transition_milestone',
        courseGroupId: 'family-1',
        premiumOfferFamilyBindingId: 'binding-1',
        specialOfferId: 'offer-1',
      );

      const args = SpecialOfferRouteArgs(authorityContext: context);

      expect(args.authorityContext, context);
    });
  });

  group('Special Offer navigation host selection', () {
    test('builds canonical app-host offer URL from frontend base URL', () {
      final uri = canonicalSpecialOfferUri(
        specialOfferId: 'offer id',
        frontendBaseUrl: 'https://app.example.invalid/',
      );

      expect(uri.toString(), 'https://app.example.invalid/offers/offer%20id');
    });

    test('uses canonical app host from marketing host', () {
      final canonicalUri = Uri.parse('https://app.example.invalid/offers/offer-1');

      expect(
        shouldOpenSpecialOfferOnCanonicalHost(
          currentUri: Uri.parse('https://studio.example.invalid/landing'),
          canonicalUri: canonicalUri,
        ),
        isTrue,
      );
      expect(
        shouldOpenSpecialOfferOnCanonicalHost(
          currentUri: Uri.parse('https://studio.example.invalid/landing'),
          canonicalUri: canonicalUri,
        ),
        isTrue,
      );
    });

    test('keeps internal app-host routing unchanged', () {
      expect(
        shouldOpenSpecialOfferOnCanonicalHost(
          currentUri: Uri.parse('https://app.example.invalid/home'),
          canonicalUri: Uri.parse('https://app.example.invalid/offers/offer-1'),
        ),
        isFalse,
      );
    });
  });
}
