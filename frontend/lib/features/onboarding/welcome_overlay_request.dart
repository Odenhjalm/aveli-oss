import 'package:flutter_riverpod/flutter_riverpod.dart';

final welcomeOverlayRequestProvider = StateProvider.family<bool, String>(
  (ref, userId) => false,
);
