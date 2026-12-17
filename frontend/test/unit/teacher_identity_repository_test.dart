import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/teacher_identity/data/teacher_identity_repository.dart';

void main() {
  test('parses public teacher identity without internal identifiers', () {
    final profile = TeacherIdentityPublicProfile.fromResponse({
      'teacher': {
        'teacher_id': 'teacher-1',
        'display_name': 'Aveli Teacher',
        'profile_image_url': 'https://media.test/avatar.jpg',
        'short_bio': 'Kort bio.',
        'profile_path': '/teacher/profile/teacher-1',
      },
      'blocks': [
        {
          'type': 'text',
          'title': 'Min väg',
          'body': 'Public teacher story.',
          'caption': null,
          'media': null,
        },
        {
          'type': 'image',
          'title': 'Diplom',
          'body': null,
          'caption': 'Public caption',
          'media': {
            'media_type': 'image',
            'state': 'ready',
            'resolved_url': 'https://media.test/diplom.jpg',
          },
        },
      ],
      'courses': const <Object?>[
        {
          'slug': 'vit-magi',
          'title': 'Vit Magi',
          'description': 'En offentlig kursbeskrivning.',
          'cover_url': 'https://media.test/course.jpg',
        },
      ],
      'special_offers': const <Object?>[
        {
          'id': 'offer-1',
          'product_title': 'Startpaket',
          'product_tagline': 'Börja här.',
          'package_description': 'Ett tryggt första steg.',
          'formatted_price': '199 kr',
          'image_url': 'https://media.test/offer.jpg',
        },
      ],
    });

    expect(profile.teacher.displayName, 'Aveli Teacher');
    expect(profile.teacher.shortBio, 'Kort bio.');
    expect(profile.blocks, hasLength(2));
    expect(profile.blocks.first.body, 'Public teacher story.');
    expect(profile.blocks.last.media?.resolvedUrl, contains('diplom.jpg'));
    expect(profile.courses.single.coverUrl, contains('course.jpg'));
    expect(profile.specialOffers.single.imageUrl, contains('offer.jpg'));
  });

  test(
    'parses editor identity with block ids for teacher-owned editing only',
    () {
      final profile = TeacherIdentityEditorProfile.fromResponse({
        'teacher_id': 'teacher-1',
        'short_bio': 'Kort bio.',
        'published': true,
        'blocks': [
          {
            'id': 'block-1',
            'position': 1,
            'type': 'text',
            'title': 'Rubrik',
            'body': 'Text',
            'caption': null,
            'media_asset_id': null,
            'media_state': null,
            'media': null,
          },
        ],
      });

      expect(profile.published, isTrue);
      expect(profile.blocks.single.id, 'block-1');
      expect(profile.blocks.single.type, 'text');
    },
  );

  test('parses media upload targets for teacher-owned media blocks', () {
    final target = TeacherIdentityMediaUploadTarget.fromResponse({
      'media_asset_id': 'media-1',
      'asset_state': 'pending_upload',
      'upload_session_id': 'media-1',
      'upload_endpoint': 'https://storage.test/upload',
      'upload_method': 'PUT',
      'upload_headers': {'x-token': 'signed'},
      'expires_at': '2026-05-31T12:00:00Z',
      'completion_endpoint': '/api/media-assets/media-1/upload-completion',
    });

    expect(target.mediaAssetId, 'media-1');
    expect(target.isDirectUploadEndpoint, isTrue);
    expect(target.uploadHeaders['x-token'], 'signed');
  });
}
