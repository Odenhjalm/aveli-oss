import 'dart:async';

import 'package:web_socket_channel/web_socket_channel.dart';

import 'package:aveli/features/classrooms/data/live_conversation_socket_channel.dart';

abstract interface class LiveConversationSocketBoundary {
  Future<LiveConversationSocketLink> connect({
    required Uri endpoint,
    required String authorization,
  });
}

abstract interface class LiveConversationSocketLink {
  Stream<Object?> get inbound;

  int? get closeCode;

  void send(String frame);

  Future<void> close();
}

final class WebSocketChannelConversationSocketBoundary
    implements LiveConversationSocketBoundary {
  const WebSocketChannelConversationSocketBoundary();

  @override
  Future<LiveConversationSocketLink> connect({
    required Uri endpoint,
    required String authorization,
  }) async {
    final channel = await connectLiveConversationSocketChannel(
      endpoint: endpoint,
      authorization: authorization,
    );
    await channel.ready;
    return _WebSocketChannelLink(channel);
  }
}

final class _WebSocketChannelLink implements LiveConversationSocketLink {
  _WebSocketChannelLink(this._channel);

  final WebSocketChannel _channel;

  @override
  Stream<Object?> get inbound => _channel.stream;

  @override
  int? get closeCode => _channel.closeCode;

  @override
  void send(String frame) => _channel.sink.add(frame);

  @override
  Future<void> close() => _channel.sink.close();
}

const liveConversationSocketCursorParam = 'after_message_sequence';

Uri liveConversationSocketEndpoint({
  required Uri apiBaseUrl,
  required String classroomId,
  String? invitedLessonId,
  int afterMessageSequence = 0,
}) {
  final scheme = switch (apiBaseUrl.scheme) {
    'https' => 'wss',
    'http' => 'ws',
    final other => other,
  };
  final basePath = apiBaseUrl.path.endsWith('/')
      ? apiBaseUrl.path.substring(0, apiBaseUrl.path.length - 1)
      : apiBaseUrl.path;
  return Uri(
    scheme: scheme,
    userInfo: apiBaseUrl.userInfo,
    host: apiBaseUrl.host,
    port: apiBaseUrl.hasPort ? apiBaseUrl.port : null,
    path: '$basePath/classrooms/$classroomId/live/conversation',
    queryParameters: afterMessageSequence > 0 || invitedLessonId != null
        ? <String, String>{
            if (invitedLessonId != null) 'live_lesson': invitedLessonId,
            if (afterMessageSequence > 0) liveConversationSocketCursorParam: '$afterMessageSequence',
          }
        : null,
  );
}
