import 'package:aveli/core/consent/pixel_dispatch.dart';

class PixelBridge {
  static void Function() registerProofReader(Future<String> Function() read) =>
      () {};

  static bool get proofEnabled => false;

  static void restoreProof(String pixelId, String eventId) {}

  static void clearProof() {}

  static void load(String pixelId) {}

  static MetaPixelDispatch track(
    String eventName,
    Map<String, Object?> params, {
    String? eventId,
  }) => MetaPixelDispatch.dropped;

  static void flush() {}

  static Map<String, String?>? clickIds() => null;

  static bool get isLoaded => false;

  static void revoke() {}
}
