import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/onboarding/data/welcome_page_projection.dart';

void main() {
  test('parses WelcomePage-v2 backend projection shape', () {
    final projection = WelcomePageProjection.fromResponse(
      _projectionResponse(
        membershipValueCards: [
          {'title': 'Medlemskapets rytm', 'body': 'Backendstyrd copy.'},
        ],
      ),
    );

    expect(projection.schemaVersion, welcomePageV2ProjectionVersion);
    expect(
      projection.text.membershipValueCards.single.title,
      'Medlemskapets rytm',
    );
    expect(
      projection.introCourses.items.single.cover?.resolvedUrl,
      contains('cover.png'),
    );
    expect(projection.specialOffer?.formattedPrice, '4 490 kr');
    expect(projection.specialOffer?.image?.aspectRatio, 1.5);
  });

  test('parses whitespace-only card body as empty display content', () {
    final projection = WelcomePageProjection.fromResponse(
      _projectionResponse(
        membershipValueCards: [
          {'title': 'Fördjupa dig direkt', 'body': ' '},
        ],
        includeIntroCourse: false,
        includeSpecialOffer: false,
      ),
    );

    expect(
      projection.text.membershipValueCards.single.title,
      'Fördjupa dig direkt',
    );
    expect(projection.text.membershipValueCards.single.body, '');
  });

  test('parses empty card body as empty display content', () {
    final projection = WelcomePageProjection.fromResponse(
      _projectionResponse(
        membershipValueCards: [
          {'title': 'Fördjupa dig direkt', 'body': ''},
        ],
        includeIntroCourse: false,
        includeSpecialOffer: false,
      ),
    );

    expect(projection.text.membershipValueCards.single.body, '');
  });

  test('still rejects empty card title', () {
    expect(
      () => WelcomePageProjection.fromResponse(
        _projectionResponse(
          membershipValueCards: [
            {'title': ' ', 'body': ''},
          ],
          includeIntroCourse: false,
          includeSpecialOffer: false,
        ),
      ),
      throwsStateError,
    );
  });

  test('rejects unsupported WelcomePage-v2 schema version', () {
    expect(
      () => WelcomePageProjection.fromResponse({
        'schema_version': 'welcome_page_v1',
        'text': {},
        'intro_courses': {},
        'special_offer': null,
        'metadata': {},
      }),
      throwsStateError,
    );
  });
}

Map<String, dynamic> _projectionResponse({
  required List<Map<String, Object?>> membershipValueCards,
  bool includeIntroCourse = true,
  bool includeSpecialOffer = true,
}) {
  return {
    'schema_version': welcomePageV2ProjectionVersion,
    'text': {
      'header': 'Nu är du redo att börja din resa i Aveli.',
      'supporting': 'Välj en introduktionskurs eller fortsätt in i appen.',
      'membership_value_cards': membershipValueCards,
      'continue_cta': 'Jag förstår hur Aveli fungerar',
    },
    'intro_courses': {
      'state': includeIntroCourse ? 'available' : 'empty',
      'items': [
        if (includeIntroCourse)
          {
            'course_id': 'course-1',
            'slug': 'intro-1',
            'title': 'Intro 1',
            'description': 'Kort beskrivning.',
            'cover_media_id': 'media-1',
            'cover': {
              'media_id': 'media-1',
              'state': 'ready',
              'resolved_url': 'https://assets.test/cover.png',
            },
            'badge_label': 'Introduktion',
            'cta': {
              'type': 'open_intro_course',
              'label': 'Visa introduktionskurs',
              'enabled': true,
              'destination_path': '/course/intro-1',
              'payload': {'course_id': 'course-1'},
              'text_id': null,
            },
          },
      ],
    },
    'special_offer': includeSpecialOffer
        ? {
            'special_offer_id': 'offer-1',
            'title': 'Komplett utbildning',
            'description': 'Backendstyrt erbjudande.',
            'formatted_price': '4 490 kr',
            'image': {
              'media_id': 'offer-media-1',
              'state': 'ready',
              'resolved_url': 'https://assets.test/offer.png',
              'compositor_version': 'v1',
              'output_width': 1200,
              'output_height': 800,
              'aspect_ratio': 1.5,
            },
            'cta': {
              'type': 'open_special_offer',
              'label': 'Se erbjudandet',
              'enabled': true,
              'destination_path': '/offers/offer-1',
              'payload': {'special_offer_id': 'offer-1'},
              'text_id': 'special_offer.cta.view_package',
            },
          }
        : null,
    'metadata': {'projection_version': welcomePageV2ProjectionVersion},
  };
}
