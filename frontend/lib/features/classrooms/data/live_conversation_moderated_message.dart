import 'dart:convert';

import 'package:equatable/equatable.dart';

import 'package:aveli/features/classrooms/data/live_conversation_delivered_message.dart';

const liveConversationModerationFrameType =
    'gathering_conversation.message_moderated';

const liveConversationModerationProjected = 'projected';

const liveConversationModerationWithdrawn = 'withdrawn';

final class LiveConversationModeratedMessage extends Equatable {
  const LiveConversationModeratedMessage({
    required this.messageId,
    required this.projected,
  });

  final String messageId;

  final LiveConversationDeliveredMessage? projected;

  bool get isWithdrawn => projected == null;

  @override
  List<Object?> get props => [messageId, projected];
}

LiveConversationModeratedMessage? parseLiveConversationModerationFrame(
  Object? frame,
) {
  final decoded = _decodeFrame(frame);
  if (decoded == null) return null;
  if (decoded['type'] != liveConversationModerationFrameType) return null;

  final messageId = decoded['message_id'];
  if (messageId is! String || messageId.isEmpty) return null;

  final disposition = decoded['disposition'];
  if (disposition == liveConversationModerationWithdrawn) {
    return LiveConversationModeratedMessage(
      messageId: messageId,
      projected: null,
    );
  }
  if (disposition != liveConversationModerationProjected) return null;

  final projected = parseLiveConversationDeliveryFrame(<String, Object?>{
    'type': liveConversationDeliveryFrameType,
    'message': decoded['message'],
  });
  if (projected == null) return null;
  if (projected.messageId != messageId) return null;

  return LiveConversationModeratedMessage(
    messageId: messageId,
    projected: projected,
  );
}

List<LiveConversationDeliveredMessage> applyLiveConversationModeratedMessage(
  List<LiveConversationDeliveredMessage> current,
  LiveConversationModeratedMessage moderated,
) {
  final projected = moderated.projected;
  if (projected != null) {
    return mergeLiveConversationDeliveredMessage(current, projected);
  }
  final remaining = <LiveConversationDeliveredMessage>[
    for (final message in current)
      if (message.messageId != moderated.messageId) message,
  ];
  return List<LiveConversationDeliveredMessage>.unmodifiable(remaining);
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
