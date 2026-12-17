import 'dart:convert';

import 'package:http/http.dart' as http;
import 'package:web_socket_channel/html.dart';
import 'package:web_socket_channel/web_socket_channel.dart';

const liveConversationSocketSubprotocol = 'aveli.live-conversation.v1';

Future<WebSocketChannel> connectLiveConversationSocketChannel({
  required Uri endpoint,
  required String authorization,
}) async {
  final pinned = _loopbackPinned(endpoint);
  final ticket = await _mintEstablishmentTicket(
    endpoint: pinned,
    authorization: authorization,
  );
  return HtmlWebSocketChannel.connect(
    pinned,
    protocols: <String>[liveConversationSocketSubprotocol, ticket],
  );
}

Uri _loopbackPinned(Uri uri) =>
    uri.host == 'localhost' ? uri.replace(host: '127.0.0.1') : uri;

Uri _ticketMintEndpoint(Uri endpoint) {
  final scheme = switch (endpoint.scheme) {
    'wss' => 'https',
    'ws' => 'http',
    final other => other,
  };
  final segments = List.of(endpoint.pathSegments);
  if (segments.isNotEmpty) {
    segments.removeLast();
  }
  final lesson = endpoint.queryParameters['live_lesson'];
  if (lesson != null) {
    segments.removeRange(segments.length - 2, segments.length);
    segments.addAll(['live-invitations', lesson]);
  }
  segments.add('socket-ticket');
  return Uri(
    scheme: scheme,
    userInfo: endpoint.userInfo,
    host: endpoint.host,
    port: endpoint.hasPort ? endpoint.port : null,
    pathSegments: segments,
  );
}

Future<String> _mintEstablishmentTicket({
  required Uri endpoint,
  required String authorization,
}) async {
  final response = await http.post(
    _ticketMintEndpoint(endpoint),
    headers: <String, String>{
      'authorization': 'Bearer $authorization',
      'accept': 'application/json',
    },
  );
  if (response.statusCode < 200 || response.statusCode >= 300) {
    throw WebSocketChannelException(
      'live_conversation_socket.ticket_refused_${response.statusCode}',
    );
  }
  final decoded = jsonDecode(response.body);
  final ticket = decoded is Map<String, Object?>
      ? (decoded['ticket'] as String?)?.trim()
      : null;
  if (ticket == null || ticket.isEmpty) {
    throw WebSocketChannelException('live_conversation_socket.ticket_malformed');
  }
  return ticket;
}
