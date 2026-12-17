import 'package:flutter/foundation.dart';

enum RouteAccessLevel { public, authenticated, teacher, admin }

@immutable
class RouteAccessMeta {
  const RouteAccessMeta({required this.level, this.redirectAuthed = false});

  final RouteAccessLevel level;
  final bool redirectAuthed;
}
