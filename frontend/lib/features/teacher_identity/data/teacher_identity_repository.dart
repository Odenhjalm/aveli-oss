import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/errors/app_failure.dart';

typedef TeacherIdentityUploadProgress = void Function(int sent, int total);

Object? _requiredField(Object? payload, String fieldName) {
  switch (payload) {
    case final Map data when data.containsKey(fieldName):
      return data[fieldName];
    case final Map _:
      throw StateError('Missing required field: $fieldName');
    default:
      throw StateError('Invalid teacher identity payload for $fieldName');
  }
}

String _requireString(Object? value, String fieldName) {
  switch (value) {
    case final String text when text.trim().isNotEmpty:
      return text.trim();
    default:
      throw StateError('Invalid teacher identity field: $fieldName');
  }
}

String? _optionalString(Object? value, String fieldName) {
  switch (value) {
    case null:
      return null;
    case final String text:
      final normalized = text.trim();
      return normalized.isEmpty ? null : normalized;
    default:
      throw StateError('Invalid teacher identity field: $fieldName');
  }
}

List<Object?> _requireList(Object? value, String fieldName) {
  switch (value) {
    case final List items:
      return List<Object?>.unmodifiable(items);
    default:
      throw StateError('Invalid teacher identity field: $fieldName');
  }
}

Map<String, String> _stringMap(Object? value, String fieldName) {
  switch (value) {
    case final Map data:
      final result = <String, String>{};
      data.forEach((key, item) {
        if (key is! String || item is! String) {
          throw StateError('Invalid teacher identity field: $fieldName');
        }
        result[key] = item;
      });
      return result;
    default:
      throw StateError('Invalid teacher identity field: $fieldName');
  }
}

@immutable
class TeacherIdentityTeacher {
  const TeacherIdentityTeacher({
    required this.teacherId,
    required this.displayName,
    required this.profileImageUrl,
    required this.shortBio,
    required this.profilePath,
  });

  final String teacherId;
  final String displayName;
  final String? profileImageUrl;
  final String shortBio;
  final String profilePath;

  factory TeacherIdentityTeacher.fromResponse(Object? payload) {
    return TeacherIdentityTeacher(
      teacherId: _requireString(
        _requiredField(payload, 'teacher_id'),
        'teacher_id',
      ),
      displayName: _requireString(
        _requiredField(payload, 'display_name'),
        'display_name',
      ),
      profileImageUrl: _optionalString(
        _requiredField(payload, 'profile_image_url'),
        'profile_image_url',
      ),
      shortBio:
          _optionalString(_requiredField(payload, 'short_bio'), 'short_bio') ??
          '',
      profilePath: _requireString(
        _requiredField(payload, 'profile_path'),
        'profile_path',
      ),
    );
  }
}

@immutable
class TeacherIdentityMedia {
  const TeacherIdentityMedia({
    required this.mediaType,
    required this.resolvedUrl,
  });

  final String mediaType;
  final String resolvedUrl;

  factory TeacherIdentityMedia.fromResponse(Object? payload) {
    return TeacherIdentityMedia(
      mediaType: _requireString(
        _requiredField(payload, 'media_type'),
        'media_type',
      ),
      resolvedUrl: _requireString(
        _requiredField(payload, 'resolved_url'),
        'resolved_url',
      ),
    );
  }
}

@immutable
class TeacherIdentityBlock {
  const TeacherIdentityBlock({
    required this.type,
    required this.title,
    required this.body,
    required this.caption,
    required this.media,
  });

  final String type;
  final String? title;
  final String? body;
  final String? caption;
  final TeacherIdentityMedia? media;

  factory TeacherIdentityBlock.fromResponse(Object? payload) {
    return TeacherIdentityBlock(
      type: _requireString(_requiredField(payload, 'type'), 'type'),
      title: _optionalString(_requiredField(payload, 'title'), 'title'),
      body: _optionalString(_requiredField(payload, 'body'), 'body'),
      caption: _optionalString(_requiredField(payload, 'caption'), 'caption'),
      media: switch (_requiredField(payload, 'media')) {
        null => null,
        final Object media => TeacherIdentityMedia.fromResponse(media),
      },
    );
  }
}

@immutable
class TeacherIdentityCourse {
  const TeacherIdentityCourse({
    required this.slug,
    required this.title,
    required this.description,
    required this.coverUrl,
  });

  final String slug;
  final String title;
  final String? description;
  final String? coverUrl;

  factory TeacherIdentityCourse.fromResponse(Object? payload) {
    return TeacherIdentityCourse(
      slug: _requireString(_requiredField(payload, 'slug'), 'slug'),
      title: _requireString(_requiredField(payload, 'title'), 'title'),
      description: _optionalString(
        _requiredField(payload, 'description'),
        'description',
      ),
      coverUrl: _optionalString(
        _requiredField(payload, 'cover_url'),
        'cover_url',
      ),
    );
  }
}

@immutable
class TeacherIdentitySpecialOffer {
  const TeacherIdentitySpecialOffer({
    required this.id,
    required this.productTitle,
    required this.productTagline,
    required this.packageDescription,
    required this.formattedPrice,
    required this.imageUrl,
  });

  final String id;
  final String productTitle;
  final String? productTagline;
  final String packageDescription;
  final String? formattedPrice;
  final String? imageUrl;

  factory TeacherIdentitySpecialOffer.fromResponse(Object? payload) {
    return TeacherIdentitySpecialOffer(
      id: _requireString(_requiredField(payload, 'id'), 'id'),
      productTitle: _requireString(
        _requiredField(payload, 'product_title'),
        'product_title',
      ),
      productTagline: _optionalString(
        _requiredField(payload, 'product_tagline'),
        'product_tagline',
      ),
      packageDescription: _requireString(
        _requiredField(payload, 'package_description'),
        'package_description',
      ),
      formattedPrice: _optionalString(
        _requiredField(payload, 'formatted_price'),
        'formatted_price',
      ),
      imageUrl: _optionalString(
        _requiredField(payload, 'image_url'),
        'image_url',
      ),
    );
  }
}

@immutable
class TeacherIdentityMediaUploadTarget {
  const TeacherIdentityMediaUploadTarget({
    required this.mediaAssetId,
    required this.assetState,
    required this.uploadSessionId,
    required this.uploadEndpoint,
    required this.uploadMethod,
    required this.uploadHeaders,
    required this.completionEndpoint,
  });

  final String mediaAssetId;
  final String assetState;
  final String uploadSessionId;
  final String uploadEndpoint;
  final String uploadMethod;
  final Map<String, String> uploadHeaders;
  final String completionEndpoint;

  bool get isDirectUploadEndpoint {
    final uri = Uri.tryParse(uploadEndpoint);
    return uri != null && uri.hasScheme;
  }

  factory TeacherIdentityMediaUploadTarget.fromResponse(Object? payload) {
    return TeacherIdentityMediaUploadTarget(
      mediaAssetId: _requireString(
        _requiredField(payload, 'media_asset_id'),
        'media_asset_id',
      ),
      assetState: _requireString(
        _requiredField(payload, 'asset_state'),
        'asset_state',
      ),
      uploadSessionId: _requireString(
        _requiredField(payload, 'upload_session_id'),
        'upload_session_id',
      ),
      uploadEndpoint: _requireString(
        _requiredField(payload, 'upload_endpoint'),
        'upload_endpoint',
      ),
      uploadMethod: _requireString(
        _requiredField(payload, 'upload_method'),
        'upload_method',
      ),
      uploadHeaders: _stringMap(
        _requiredField(payload, 'upload_headers'),
        'upload_headers',
      ),
      completionEndpoint: _requireString(
        _requiredField(payload, 'completion_endpoint'),
        'completion_endpoint',
      ),
    );
  }
}

@immutable
class TeacherIdentityPublicProfile {
  const TeacherIdentityPublicProfile({
    required this.teacher,
    required this.blocks,
    required this.courses,
    required this.specialOffers,
  });

  final TeacherIdentityTeacher teacher;
  final List<TeacherIdentityBlock> blocks;
  final List<TeacherIdentityCourse> courses;
  final List<TeacherIdentitySpecialOffer> specialOffers;

  factory TeacherIdentityPublicProfile.fromResponse(Object? payload) {
    return TeacherIdentityPublicProfile(
      teacher: TeacherIdentityTeacher.fromResponse(
        _requiredField(payload, 'teacher'),
      ),
      blocks: _requireList(
        _requiredField(payload, 'blocks'),
        'blocks',
      ).map(TeacherIdentityBlock.fromResponse).toList(growable: false),
      courses: _requireList(
        _requiredField(payload, 'courses'),
        'courses',
      ).map(TeacherIdentityCourse.fromResponse).toList(growable: false),
      specialOffers: _requireList(
        _requiredField(payload, 'special_offers'),
        'special_offers',
      ).map(TeacherIdentitySpecialOffer.fromResponse).toList(growable: false),
    );
  }
}

@immutable
class TeacherIdentityEditorBlock {
  const TeacherIdentityEditorBlock({
    required this.id,
    required this.position,
    required this.type,
    required this.title,
    required this.body,
    required this.caption,
    required this.mediaState,
  });

  final String id;
  final int position;
  final String type;
  final String? title;
  final String? body;
  final String? caption;
  final String? mediaState;

  factory TeacherIdentityEditorBlock.fromResponse(Object? payload) {
    return TeacherIdentityEditorBlock(
      id: _requireString(_requiredField(payload, 'id'), 'id'),
      position: switch (_requiredField(payload, 'position')) {
        final int value => value,
        _ => throw StateError('Invalid teacher identity field: position'),
      },
      type: _requireString(_requiredField(payload, 'type'), 'type'),
      title: _optionalString(_requiredField(payload, 'title'), 'title'),
      body: _optionalString(_requiredField(payload, 'body'), 'body'),
      caption: _optionalString(_requiredField(payload, 'caption'), 'caption'),
      mediaState: _optionalString(
        _requiredField(payload, 'media_state'),
        'media_state',
      ),
    );
  }
}

@immutable
class TeacherIdentityEditorProfile {
  const TeacherIdentityEditorProfile({
    required this.teacherId,
    required this.shortBio,
    required this.published,
    required this.blocks,
  });

  final String teacherId;
  final String shortBio;
  final bool published;
  final List<TeacherIdentityEditorBlock> blocks;

  factory TeacherIdentityEditorProfile.fromResponse(Object? payload) {
    return TeacherIdentityEditorProfile(
      teacherId: _requireString(
        _requiredField(payload, 'teacher_id'),
        'teacher_id',
      ),
      shortBio:
          _optionalString(_requiredField(payload, 'short_bio'), 'short_bio') ??
          '',
      published: switch (_requiredField(payload, 'published')) {
        final bool value => value,
        _ => throw StateError('Invalid teacher identity field: published'),
      },
      blocks: _requireList(
        _requiredField(payload, 'blocks'),
        'blocks',
      ).map(TeacherIdentityEditorBlock.fromResponse).toList(growable: false),
    );
  }
}

class TeacherIdentityRepository {
  const TeacherIdentityRepository({required ApiClient client})
    : _client = client;

  final ApiClient _client;
  static const _mediaUploadTimeout = Duration(minutes: 15);

  Future<TeacherIdentityPublicProfile> fetchPublicTeacherIdentity(
    String teacherId,
  ) async {
    try {
      final encoded = Uri.encodeComponent(teacherId);
      final response = await _client.raw.get<Object?>(
        '/api/teacher-identities/$encoded',
      );
      return TeacherIdentityPublicProfile.fromResponse(response.data);
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }

  Future<TeacherIdentityEditorProfile> fetchEditorIdentity() async {
    try {
      final response = await _client.raw.get<Object?>(
        '/api/teacher-identities/me',
      );
      return TeacherIdentityEditorProfile.fromResponse(response.data);
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }

  Future<TeacherIdentityEditorProfile> updateEditorIdentity({
    required String shortBio,
    required bool published,
  }) async {
    try {
      final response = await _client.raw.patch<Object?>(
        '/api/teacher-identities/me',
        data: <String, Object?>{'short_bio': shortBio, 'published': published},
      );
      return TeacherIdentityEditorProfile.fromResponse(response.data);
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }

  Future<TeacherIdentityEditorProfile> createTextBlock({
    required String title,
    required String body,
  }) async {
    try {
      final response = await _client.raw.post<Object?>(
        '/api/teacher-identities/me/blocks',
        data: <String, Object?>{'type': 'text', 'title': title, 'body': body},
      );
      return TeacherIdentityEditorProfile.fromResponse(response.data);
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }

  Future<TeacherIdentityEditorProfile> createMediaBlock({
    required String type,
    required String title,
    required String caption,
    required Uint8List data,
    required String filename,
    required String mimeType,
    TeacherIdentityUploadProgress? onProgress,
  }) async {
    try {
      final upload = await _requestMediaUploadTarget(
        type: type,
        filename: filename,
        mimeType: mimeType,
        sizeBytes: data.length,
      );
      if (upload.assetState != 'pending_upload') {
        throw StateError('Teacher Identity upload target has invalid state.');
      }
      if (upload.uploadMethod.toUpperCase() != 'PUT') {
        throw StateError('Teacher Identity upload target must use PUT.');
      }
      final directUpload = upload.isDirectUploadEndpoint;
      await _client.raw.request<Object?>(
        upload.uploadEndpoint,
        data: data,
        options: Options(
          method: upload.uploadMethod,
          contentType: mimeType,
          headers: <String, Object?>{
            if (directUpload) ...upload.uploadHeaders,
            if (!directUpload) 'X-Aveli-Upload-Session': upload.uploadSessionId,
          },
          sendTimeout: _mediaUploadTimeout,
          receiveTimeout: _mediaUploadTimeout,
          extra: directUpload ? const {'skipAuth': true} : null,
        ),
        onSendProgress: onProgress,
      );
      await _completeMediaUpload(upload);
      final response = await _client.raw.post<Object?>(
        '/api/teacher-identities/me/blocks',
        data: <String, Object?>{
          'type': type,
          'title': title,
          'caption': caption,
          'media_asset_id': upload.mediaAssetId,
        },
      );
      return TeacherIdentityEditorProfile.fromResponse(response.data);
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }

  Future<TeacherIdentityEditorProfile> updateTextBlock({
    required String blockId,
    required String title,
    required String body,
  }) async {
    try {
      final encoded = Uri.encodeComponent(blockId);
      final response = await _client.raw.patch<Object?>(
        '/api/teacher-identities/me/blocks/$encoded',
        data: <String, Object?>{'title': title, 'body': body},
      );
      return TeacherIdentityEditorProfile.fromResponse(response.data);
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }

  Future<void> deleteBlock(String blockId) async {
    try {
      final encoded = Uri.encodeComponent(blockId);
      await _client.raw.delete<Object?>(
        '/api/teacher-identities/me/blocks/$encoded',
      );
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }

  Future<TeacherIdentityMediaUploadTarget> _requestMediaUploadTarget({
    required String type,
    required String filename,
    required String mimeType,
    required int sizeBytes,
  }) async {
    final response = await _client.raw.post<Object?>(
      '/api/teacher-identities/me/media-assets/upload-url',
      data: <String, Object?>{
        'media_type': type,
        'filename': filename,
        'mime_type': mimeType,
        'size_bytes': sizeBytes,
      },
    );
    return TeacherIdentityMediaUploadTarget.fromResponse(response.data);
  }

  Future<void> _completeMediaUpload(
    TeacherIdentityMediaUploadTarget upload,
  ) async {
    final response = await _client.raw.post<Object?>(
      upload.completionEndpoint,
      data: const <String, Object?>{},
    );
    final mediaAssetId = _requireString(
      _requiredField(response.data, 'media_asset_id'),
      'media_asset_id',
    );
    if (mediaAssetId != upload.mediaAssetId) {
      throw StateError('Teacher Identity upload completion returned wrong id.');
    }
    final assetState = _requireString(
      _requiredField(response.data, 'asset_state'),
      'asset_state',
    );
    if (assetState != 'uploaded') {
      throw StateError(
        'Teacher Identity upload completion returned bad state.',
      );
    }
  }
}
