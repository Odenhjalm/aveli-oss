import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/auth_repository.dart' show apiClientProvider;
import 'package:aveli/features/classrooms/data/live_conversation_delivered_message.dart';

class GatheringConversationModerationRepository {
  GatheringConversationModerationRepository(this._client);

  final ApiClient _client;

  Future<LiveConversationDeliveredMessage> hideMessage({
    required String gatheringId,
    required String messageId,
  }) {
    return _submit(
      gatheringId: gatheringId,
      messageId: messageId,
      action: 'hide',
      reasonCode: 'teacher_moderation_hide',
    );
  }

  Future<LiveConversationDeliveredMessage> restoreMessage({
    required String gatheringId,
    required String messageId,
  }) {
    return _submit(
      gatheringId: gatheringId,
      messageId: messageId,
      action: 'restore',
      reasonCode: 'teacher_moderation_restore',
    );
  }

  Future<LiveConversationDeliveredMessage> redactMessage({
    required String gatheringId,
    required String messageId,
  }) {
    return _submit(
      gatheringId: gatheringId,
      messageId: messageId,
      action: 'redact',
      reasonCode: 'teacher_moderation_redact',
    );
  }

  Future<LiveConversationDeliveredMessage> deleteMessage({
    required String gatheringId,
    required String messageId,
  }) {
    return _submit(
      gatheringId: gatheringId,
      messageId: messageId,
      action: 'delete',
      reasonCode: 'teacher_moderation_delete',
    );
  }

  Future<LiveConversationDeliveredMessage> _submit({
    required String gatheringId,
    required String messageId,
    required String action,
    required String reasonCode,
  }) async {
    final encodedGatheringId = Uri.encodeComponent(gatheringId.trim());
    final encodedMessageId = Uri.encodeComponent(messageId.trim());
    final response = await _client.raw.post<Object?>(
      '/studio/gatherings/$encodedGatheringId'
      '/conversation/messages/$encodedMessageId/$action',
      data: <String, Object?>{'reason_code': reasonCode},
    );

    final payload = response.data;
    if (payload is! Map) {
      throw StateError('Gathering Conversation moderation returned no payload');
    }
    final moderated = parseLiveConversationDeliveryFrame(<String, Object?>{
      'type': liveConversationDeliveryFrameType,
      'message': payload['message'],
    });
    if (moderated == null) {
      throw StateError(
        'Gathering Conversation moderation returned no projected message',
      );
    }
    return moderated;
  }
}

final gatheringConversationModerationRepositoryProvider =
    Provider<GatheringConversationModerationRepository>((ref) {
      return GatheringConversationModerationRepository(
        ref.watch(apiClientProvider),
      );
    });
