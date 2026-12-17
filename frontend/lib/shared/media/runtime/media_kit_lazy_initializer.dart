import 'package:media_kit/media_kit.dart';

bool _initialized = false;

void ensureMediaKitInitializedForPlayback() {
  if (_initialized) {
    return;
  }
  MediaKit.ensureInitialized();
  _initialized = true;
}
