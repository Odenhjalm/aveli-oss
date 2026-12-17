import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_paths.dart';
import 'package:aveli/features/discovery/data/discovery_repository.dart';
import 'package:aveli/features/offers/data/special_offer_price_quote.dart';

import '../helpers/special_offer_price_quote_test_utils.dart';

void main() {
  group('typed discovery repository models', () {
    test('value summary uses server display text and remains optional', () {
      final payload = _specialOfferItem(0);
      expect(
        DiscoverySpecialOfferItem.fromResponse(payload).valueSummary,
        isNull,
      );
      payload['value_summary'] = {
        'package_price_text': 'Paketpris: 3 990 kr.',
        'calculation_text': 'Medlemskap månadsvis: 9 × 130 kr = 1 170 kr.',
        'saving_text': null,
      };
      final value = DiscoverySpecialOfferItem.fromResponse(payload)
          .valueSummary!;
      expect(value.packagePriceText, 'Paketpris: 3 990 kr.');
      expect(value.calculationText, contains('9 × 130 kr'));
      expect(value.savingText, isNull);
      payload['value_summary'] = {'package_price_text': 'Paketpris: 3 990 kr.'};
      expect(
        () => DiscoverySpecialOfferItem.fromResponse(payload),
        throwsStateError,
      );
    });
    test('package quote retains server price and membership terms', () {
      final item = DiscoverySpecialOfferItem.fromResponse({
        ..._specialOfferItem(0),
        'price_quote': specialOfferPriceQuotePayload(
          includedMembershipDays: 30,
          ownedCourses: [
            specialOfferOwnedCourseCreditPayload(
              allocationNote: 'Beräknat från ditt tidigare paketköp.',
            ),
          ],
        ),
      });
      expect(item.priceQuote?.quoteId, 'quote-1');
      expect(item.priceQuote?.payableAmountCents, 300000);
      expect(item.priceQuote?.deductionAmountCents, 99000);
      expect(item.priceQuote?.formattedPayablePrice, '3 000 kr');
      expect(item.priceQuote?.includedMembershipDays, 30);
      final course = item.priceQuote!.ownedCourses.single;
      expect(course.courseId, 'owned-course-1');
      expect(course.courseTitle, 'Medial utveckling');
      expect(course.paidAmountCents, 149000);
      expect(course.deductionAmountCents, 99000);
      expect(course.formattedPaidAmount, '1 490 kr');
      expect(course.formattedDeduction, '990 kr');
      expect(course.allocationNote, 'Beräknat från ditt tidigare paketköp.');
    });

    test(
      'legacy quotes without course detail keep their authoritative total',
      () {
        final payload = specialOfferPriceQuotePayload()
          ..remove('owned_courses');
        final quote = SpecialOfferPriceQuote.fromResponse(payload);
        expect(quote.ownedCourses, isEmpty);
        expect(quote.formattedPayablePrice, '3 000 kr');
      },
    );

    test('course credit requires server formatted monetary values', () {
      final course = specialOfferOwnedCourseCreditPayload()
        ..remove('formatted_paid_amount');
      expect(
        () => SpecialOfferPriceQuote.fromResponse(
          specialOfferPriceQuotePayload(ownedCourses: [course]),
        ),
        throwsFormatException,
      );
    });

    test(
      'malformed supplied quote cannot silently fall back to list price',
      () {
        expect(
          () => DiscoverySpecialOfferItem.fromResponse({
            ..._specialOfferItem(0),
            'price_quote': {
              ...specialOfferPriceQuotePayload(),
              'payable_amount_cents': '300000',
            },
          }),
          throwsFormatException,
        );
      },
    );

    test('fully owned quote retains zero payable without another purchase', () {
      final quote = SpecialOfferPriceQuote.fromResponse(
        specialOfferPriceQuotePayload(allCoursesOwned: true),
      );
      expect(quote.allCoursesOwned, isTrue);
      expect(quote.payableAmountCents, 0);
    });

    test(
      'parses mixed course and special offer payloads without masquerading',
      () {
        final feed = DiscoveryFeed.fromResponse({
          'surface': 'home',
          'items': [_courseItem(0), _specialOfferItem(1)],
          'metadata': {
            'surface': 'home',
            'item_count': 2,
            'course_count': 1,
            'special_offer_count': 1,
            'algorithm_version': 'typed_discovery_v1',
            'density_policy_version': 'bounded_special_offer_density_v1',
            'candidate_set_hash': 'candidate-set',
          },
        });

        expect(feed.surface, 'home');
        expect(feed.items, hasLength(2));
        expect(feed.items.first, isA<DiscoveryCourseItem>());
        expect(feed.items.last, isA<DiscoverySpecialOfferItem>());

        final offer = feed.items.last as DiscoverySpecialOfferItem;
        expect(offer.productTitle, 'Änglautbildning');
        expect(offer.teacher?.shortBio, 'Kort lärarbio.');
        expect(offer.teacher?.profilePath, '/teacher/profile/teacher-1');
        expect(offer.checkoutReady, isTrue);
        expect(offer.checkoutAvailable, isFalse);
        expect(offer.placement?.position, 1);
      },
    );

    test('unknown item types remain inert for renderers', () {
      final item = DiscoveryItem.fromResponse({
        'type': 'future_runtime_entity',
      });

      expect(item, isA<UnknownDiscoveryItem>());
      expect(item.type, 'future_runtime_entity');
      expect(item.placement, isNull);
    });

    test('parses package view projection with public course shells only', () {
      final view = SpecialOfferPackageView.fromResponse({
        'item': _specialOfferItem(0),
        'metadata': {
          'projection_version': 'special_offer_package_view_v1',
          'projection_hash': 'projection-hash',
        },
        'structure_visibility': 'public_generic',
        'courses': [
          {
            'course_position': 1,
            'course_title': 'Course 1',
            'lessons': [
              {
                'position': 1,
                'label': 'Lektion 1',
                'exercises': [
                  {'position': 1, 'label': 'Övning 1'},
                ],
              },
            ],
          },
        ],
      });

      expect(view.item.productTitle, 'Änglautbildning');
      expect(view.item.includedCourses.single.title, 'Course 1');
      expect(
        view.item.includedCourses.single.description,
        'Course 1 public description.',
      );
      expect(view.item.includedCourses.single.lessonCount, 12);
      expect(view.item.includedCourses.single.exerciseCount, 4);
      expect(view.metadata.projectionVersion, 'special_offer_package_view_v1');
      expect(
        view.structureVisibility,
        SpecialOfferPackageStructureVisibility.publicGeneric,
      );
      expect(view.courses.single.coursePosition, 1);
      expect(view.courses.single.courseTitle, 'Course 1');
      expect(view.courses.single.lessons.single.label, 'Lektion 1');
      expect(
        view.courses.single.lessons.single.exercises.single.label,
        'Övning 1',
      );
    });

    test('lesson previews accept optional editorial descriptions', () {
      final payload = <String, Object?>{
        'position': 1,
        'label': 'Introduktion',
        'exercises': <Object?>[],
      };
      expect(
        SpecialOfferPackageStructureLesson.fromResponse(payload)
            .previewDescription,
        isNull,
      );
      for (final empty in <Object?>[null, '  ']) {
        expect(
          SpecialOfferPackageStructureLesson.fromResponse({
            ...payload,
            'preview_description': empty,
          }).previewDescription,
          isNull,
        );
      }
      expect(
        SpecialOfferPackageStructureLesson.fromResponse({
          ...payload,
          'preview_description': '  I den här lektionen möter du kursens teman.  ',
        }).previewDescription,
        'I den här lektionen möter du kursens teman.',
      );
      expect(
        () => SpecialOfferPackageStructureLesson.fromResponse({
          ...payload,
          'preview_description': 42,
        }),
        throwsStateError,
      );
    });

    test('course showcase source remains render-only for typed discovery', () {
      final source = File('lib/shared/widgets/courses_showcase_section.dart')
          .readAsStringSync();

      expect(source, contains('discoveryFeedProvider'));
      expect(source, contains('DiscoverySpecialOfferItem'));
      expect(source, isNot(contains('CourseEntryViewData')));
      expect(source, isNot(contains('..sort(')));
      expect(source, isNot(contains('.sort(')));
      expect(source, isNot(contains('special-offer slug')));
    });

    test('course catalog featured packages use dedicated API path', () {
      final source = File(
        'lib/features/discovery/data/discovery_repository.dart',
      ).readAsStringSync();

      expect(
        ApiPaths.discoveryCourseCatalogFeaturedPackages,
        '/api/discovery/course-catalog/featured-packages',
      );
      expect(source, contains('fetchCourseCatalogFeaturedPackages'));
      expect(
        source,
        contains('ApiPaths.discoveryCourseCatalogFeaturedPackages'),
      );
    });
  });
}

Map<String, Object?> _courseItem(int position) {
  return {
    'type': 'course',
    'course': {
      'id': 'course-1',
      'slug': 'course-1',
      'title': 'Course 1',
      'description': 'Backend course description',
      'teacher': {'user_id': 'teacher-1', 'display_name': 'Aveli Teacher'},
      'family': {'id': 'family-1', 'name': 'Family 1'},
      'course_group_id': 'family-1',
      'group_position': 1,
      'cover_media_id': null,
      'cover': null,
      'price_amount_cents': 9900,
      'drip_enabled': false,
      'drip_interval_days': null,
      'required_enrollment_source': 'purchase',
      'enrollable': false,
      'purchasable': true,
    },
    'cta': {
      'type': 'view_course',
      'text_id': 'discovery.course.cta.view',
      'enabled': true,
      'action': null,
      'reason_code': null,
    },
    'access': {'state': 'course_available', 'reason_code': null},
    'placement': _placement(
      surface: 'home',
      position: position,
      itemType: 'course',
      itemKey: 'course:course-1',
    ),
  };
}

Map<String, Object?> _specialOfferItem(int position) {
  return {
    'type': 'special_offer',
    'id': 'offer-1',
    'product_title': 'Änglautbildning',
    'product_tagline': 'Premiumresa',
    'package_description': 'Ett backendstyrt paket.',
    'teacher': {
      'teacher_id': 'teacher-1',
      'display_name': 'Aveli Teacher',
      'profile_image_url': 'https://assets.test/avatar.jpg',
      'short_bio': 'Kort lärarbio.',
      'profile_path': '/teacher/profile/teacher-1',
    },
    'image': {
      'media_id': 'media-1',
      'state': 'ready',
      'resolved_url': 'https://assets.test/offer.jpg',
      'compositor_version': 'landscape_luxury_hybrid_v1',
      'output_width': 1600,
      'output_height': 1000,
      'aspect_ratio': 1.6,
    },
    'included_course_count': 1,
    'included_courses': [
      {
        'course_id': 'course-1',
        'slug': 'course-1',
        'title': 'Course 1',
        'description': 'Course 1 public description.',
        'position': 1,
        'group_position': 1,
        'lesson_count': 12,
        'exercise_count': 4,
        'cover_media_id': null,
        'cover': null,
      },
    ],
    'readiness': {
      'lifecycle_status': 'active',
      'product_title_ready': true,
      'product_description_ready': true,
      'product_surface_ready_for_discovery': true,
      'image_current': true,
      'image_blocked_reason': null,
      'prepared': true,
      'sellable': true,
      'checkout_ready': true,
      'checkout_available': false,
      'commerce_status': null,
      'blocked_reason': null,
      'ready_for_discovery': true,
    },
    'checkout_ready': true,
    'checkout_available': false,
    'cta': {
      'type': 'view_package',
      'text_id': 'discovery.special_offer.cta.view_package',
      'enabled': true,
      'action': {
        'type': 'special_offer_package',
        'special_offer_id': 'offer-1',
      },
      'reason_code': null,
    },
    'access': {'state': 'package_preview_available', 'reason_code': null},
    'placement': _placement(
      surface: 'home',
      position: position,
      itemType: 'special_offer',
      itemKey: 'special_offer:offer-1',
    ),
  };
}

Map<String, Object?> _placement({
  required String surface,
  required int position,
  required String itemType,
  required String itemKey,
}) {
  return {
    'surface': surface,
    'position': position,
    'item_key': itemKey,
    'item_type': itemType,
    'algorithm_version': 'typed_discovery_v1',
    'density_policy_version': 'bounded_special_offer_density_v1',
    'candidate_set_hash': 'candidate-set',
  };
}
