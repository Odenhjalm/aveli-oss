import 'dart:io';

import 'package:web_socket_channel/io.dart';
import 'package:web_socket_channel/web_socket_channel.dart';

Future<WebSocketChannel> connectLiveConversationSocketChannel({
  required Uri endpoint,
  required String authorization,
}) async {
  final socket = await WebSocket.connect(
    endpoint.toString(),
    headers: <String, dynamic>{
      HttpHeaders.authorizationHeader: 'Bearer $authorization',
    },
  );
  return IOWebSocketChannel(socket);
}
