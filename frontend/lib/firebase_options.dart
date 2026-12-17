import 'package:firebase_core/firebase_core.dart';

/// Public client identifiers must come from the operator's own test project.
abstract final class DefaultFirebaseOptions {
  static const _api = String.fromEnvironment('FIREBASE_API_KEY');
  static const _app = String.fromEnvironment('FIREBASE_APP_ID');
  static const _sender = String.fromEnvironment('FIREBASE_MESSAGING_SENDER_ID');
  static const _project = String.fromEnvironment('FIREBASE_PROJECT_ID');

  static bool get configured =>
      _api.isNotEmpty &&
      _app.isNotEmpty &&
      _sender.isNotEmpty &&
      _project.isNotEmpty;

  static FirebaseOptions get currentPlatform {
    if (!configured) {
      throw StateError('No Firebase project selected.');
    }
    return const FirebaseOptions(
      apiKey: _api,
      appId: _app,
      messagingSenderId: _sender,
      projectId: _project,
    );
  }
}
