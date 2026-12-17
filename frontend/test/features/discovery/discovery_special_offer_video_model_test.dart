import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/discovery/data/discovery_repository.dart';

Map<String, Object?> _itemPayload({Object? video, bool includeVideo = true}) {
  return <String, Object?>{
    'type': 'special_offer',
    'id': 'offer-1',
    'product_title': 'Änglautbildning',
    'product_tagline': null,
    'package_description': 'En godkänd paketberättelse.',
    'formatted_price': '1 999 kr',
    'teacher': null,
    'image': <String, Object?>{
      'media_id': 'image-1',
      'state': 'ready',
      'resolved_url': 'https://assets.test/special-offer.jpg',
      'compositor_version': null,
      'output_width': null,
      'output_height': null,
      'aspect_ratio': null,
    },
    if (includeVideo) 'video': video,
    'included_course_count': 0,
    'included_courses': const <Object?>[],
    'readiness': <String, Object?>{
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
    'cta': <String, Object?>{
      'type': 'start_journey',
      'text_id': 'acquisition.start_journey',
      'enabled': true,
      'action': <String, Object?>{'type': 'create_acquisition_intent'},
      'reason_code': null,
    },
    'access': <String, Object?>{'state': 'available', 'reason_code': null},
    'placement': <String, Object?>{
      'surface': 'package_view',
      'position': 0,
      'item_key': 'special_offer:offer-1',
      'item_type': 'special_offer',
      'algorithm_version': 'typed_discovery_v1',
      'density_policy_version': 'v1',
      'candidate_set_hash': 'hash',
    },
  };
}

void main() {
  test('video null parses to no video', () {
    final item = DiscoverySpecialOfferItem.fromResponse(_itemPayload());
    expect(item.video, isNull);
    expect(item.image?.resolvedUrl, 'https://assets.test/special-offer.jpg');
  });

  test('a backend without the field parses to no video', () {
    final item = DiscoverySpecialOfferItem.fromResponse(
      _itemPayload(includeVideo: false),
    );
    expect(item.video, isNull);
  });

  test('the governed video form parses with its resolved_url unchanged', () {
    const url =
        'https://storage.test/storage/v1/object/public/public-media/media/v-1/playback/hls/index.m3u8';
    final item = DiscoverySpecialOfferItem.fromResponse(
      _itemPayload(
        video: <String, Object?>{
          'media_id': 'v-1',
          'state': 'ready',
          'resolved_url': url,
        },
      ),
    );
    expect(item.video, isNotNull);
    expect(item.video!.mediaId, 'v-1');
    expect(item.video!.state, 'ready');
    expect(item.video!.resolvedUrl, url);
  });

  test('a video missing a field is rejected like an image missing one', () {
    for (final field in const ['media_id', 'state', 'resolved_url']) {
      final video = <String, Object?>{
        'media_id': 'v-1',
        'state': 'ready',
        'resolved_url': 'https://storage.test/index.m3u8',
      }..remove(field);
      expect(
        () =>
            DiscoverySpecialOfferItem.fromResponse(_itemPayload(video: video)),
        throwsStateError,
        reason: field,
      );
    }
    final image = Map<String, Object?>.from(
      _itemPayload()['image']! as Map<String, Object?>,
    )..remove('resolved_url');
    expect(
      () => DiscoverySpecialOfferImage.fromResponse(image),
      throwsStateError,
    );
  });
}
