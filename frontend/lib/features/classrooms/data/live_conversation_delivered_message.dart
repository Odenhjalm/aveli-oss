import 'dart:convert';

import 'package:equatable/equatable.dart';

const liveConversationDeliveryFrameType =
    'gathering_conversation.message_delivered';

final class LiveConversationDeliveredMessage extends Equatable {
  const LiveConversationDeliveredMessage({
    required this.messageId,
    required this.messageSequence,
    required this.authorSubjectId,
    required this.authorState,
    required this.authorDisplayName,
    required this.authorAvatarUrl,
    required this.visibilityState,
    required this.messageBody,
    required this.createdAt,
    required this.updatedAt,
  });

  final String messageId;

  final int messageSequence;
  final String? authorSubjectId;
  final String authorState;

  final String authorDisplayName;

  final String? authorAvatarUrl;

  final String visibilityState;
  final String? messageBody;
  final DateTime createdAt;
  final DateTime updatedAt;

  @override
  List<Object?> get props => [
    messageId,
    messageSequence,
    authorSubjectId,
    authorState,
    authorDisplayName,
    authorAvatarUrl,
    visibilityState,
    messageBody,
    createdAt,
    updatedAt,
  ];
}

LiveConversationDeliveredMessage? parseLiveConversationDeliveryFrame(
  Object? frame,
) {
  final decoded = _decodeFrame(frame);
  if (decoded == null) return null;
  if (decoded['type'] != liveConversationDeliveryFrameType) return null;

  final message = decoded['message'];
  if (message is! Map) return null;

  final messageId = message['message_id'];
  if (messageId is! String || messageId.isEmpty) return null;

  final messageSequence = message['message_sequence'];
  if (messageSequence is! int || messageSequence < 1) return null;

  final visibilityState = message['visibility_state'];
  if (visibilityState is! String || visibilityState.isEmpty) return null;

  final authorState = message['author_state'];
  if (authorState is! String || authorState.isEmpty) return null;

  final authorDisplay = message['author_display'];
  if (authorDisplay is! Map) return null;
  final authorDisplayName = authorDisplay['display_name'];
  if (authorDisplayName is! String || authorDisplayName.trim().isEmpty) {
    return null;
  }
  final authorAvatarUrl = authorDisplay['avatar_url'];

  final createdAt = _parseTimestamp(message['created_at']);
  final updatedAt = _parseTimestamp(message['updated_at']);
  if (createdAt == null || updatedAt == null) return null;

  final authorSubjectId = message['author_subject_id'];
  final messageBody = message['message_body'];

  return LiveConversationDeliveredMessage(
    messageId: messageId,
    messageSequence: messageSequence,
    authorSubjectId: authorSubjectId is String ? authorSubjectId : null,
    authorState: authorState,
    authorDisplayName: authorDisplayName,
    authorAvatarUrl: authorAvatarUrl is String && authorAvatarUrl.isNotEmpty
        ? authorAvatarUrl
        : null,
    visibilityState: visibilityState,
    messageBody: messageBody is String ? messageBody : null,
    createdAt: createdAt,
    updatedAt: updatedAt,
  );
}

List<LiveConversationDeliveredMessage> mergeLiveConversationDeliveredMessage(
  List<LiveConversationDeliveredMessage> current,
  LiveConversationDeliveredMessage delivered,
) {
  final byMessageId = <String, LiveConversationDeliveredMessage>{
    for (final message in current) message.messageId: message,
  };
  byMessageId[delivered.messageId] = delivered;

  final ordered = byMessageId.values.toList()
    ..sort((a, b) => a.messageSequence.compareTo(b.messageSequence));
  return List<LiveConversationDeliveredMessage>.unmodifiable(ordered);
}

const liveConversationIntentFrameType = 'gathering_conversation.message_intent';

String encodeLiveConversationMessageIntent(String messageBody) {
  return jsonEncode(<String, Object?>{
    'type': liveConversationIntentFrameType,
    'message_body': messageBody,
  });
}

final class LiveConversationPendingIntent extends Equatable {
  const LiveConversationPendingIntent({
    required this.localId,
    required this.messageBody,
  });

  final String localId;
  final String messageBody;

  @override
  List<Object?> get props => [localId, messageBody];
}

List<LiveConversationPendingIntent> reconcileLiveConversationPendingIntents(
  List<LiveConversationPendingIntent> pending,
  LiveConversationDeliveredMessage delivered, {
  List<LiveConversationDeliveredMessage> alreadyDelivered =
      const <LiveConversationDeliveredMessage>[],
  String? authoringSubjectId,
}) {
  if (pending.isEmpty) return pending;
  final body = delivered.messageBody;
  if (body == null) return pending;
  if (authoringSubjectId != null &&
      delivered.authorSubjectId != authoringSubjectId) {
    return pending;
  }
  if (alreadyDelivered.any(
    (message) => message.messageId == delivered.messageId,
  )) {
    return pending;
  }

  final index = pending.indexWhere((intent) => intent.messageBody == body);
  if (index < 0) return pending;

  final settled = List<LiveConversationPendingIntent>.of(pending)
    ..removeAt(index);
  return List<LiveConversationPendingIntent>.unmodifiable(settled);
}

Map<Object?, Object?>? _decodeFrame(Object? frame) {
  if (frame is Map) return frame;
  if (frame is! String) return null;
  try {
    final decoded = jsonDecode(frame);
    return decoded is Map ? decoded : null;
  } on FormatException {
    return null;
  }
}

DateTime? _parseTimestamp(Object? value) {
  return value is String ? DateTime.tryParse(value) : null;
}
