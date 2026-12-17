import 'package:firebase_core/firebase_core.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/firebase_options.dart';

enum FirebaseBootstrapStatus { ready, skipped, failed }

@immutable
class FirebaseBootstrapState {
  const FirebaseBootstrapState._({
    required this.status,
    this.error,
    this.stackTrace,
  });

  const FirebaseBootstrapState.ready()
    : this._(status: FirebaseBootstrapStatus.ready);

  const FirebaseBootstrapState.skipped()
    : this._(status: FirebaseBootstrapStatus.skipped);

  const FirebaseBootstrapState.failed(Object error, StackTrace stackTrace)
    : this._(
        status: FirebaseBootstrapStatus.failed,
        error: error,
        stackTrace: stackTrace,
      );

  final FirebaseBootstrapStatus status;
  final Object? error;
  final StackTrace? stackTrace;

  bool get isReady => status == FirebaseBootstrapStatus.ready;
  bool get isFailure => status == FirebaseBootstrapStatus.failed;
}

const firebaseBootstrapSkipped = FirebaseBootstrapState.skipped();

final firebaseBootstrapStateProvider = Provider<FirebaseBootstrapState>(
  (_) => firebaseBootstrapSkipped,
);

Future<FirebaseBootstrapState> initializeAveliFirebase() async {
  if (!_requiresFirebaseBootstrap || !DefaultFirebaseOptions.configured) {
    debugPrint('AveliFirebaseBootstrap: skipped for current platform');
    return const FirebaseBootstrapState.skipped();
  }

  try {
    if (Firebase.apps.isEmpty) {
      await Firebase.initializeApp(
        options: DefaultFirebaseOptions.currentPlatform,
      );
    }
    debugPrint('AveliFirebaseBootstrap: Dart Firebase.initializeApp completed');
    return const FirebaseBootstrapState.ready();
  } catch (error, stackTrace) {
    debugPrint('AveliFirebaseBootstrap: Dart Firebase.initializeApp failed');
    return FirebaseBootstrapState.failed(error, stackTrace);
  }
}

bool get _requiresFirebaseBootstrap {
  if (kIsWeb) return false;
  return switch (defaultTargetPlatform) {
    TargetPlatform.iOS => true,
    TargetPlatform.android ||
    TargetPlatform.fuchsia ||
    TargetPlatform.linux ||
    TargetPlatform.macOS ||
    TargetPlatform.windows => false,
  };
}
