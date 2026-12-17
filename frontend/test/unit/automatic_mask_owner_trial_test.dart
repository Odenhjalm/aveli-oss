import 'dart:async';
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:dio/dio.dart';
import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/features/classrooms/application/automatic_mask_owner_trial_controller.dart';
import 'package:aveli/features/classrooms/data/automatic_mask_owner_trial_repository.dart';
import 'package:aveli/shared/media/processing/video_effects_processor.dart';

const trialClassroom = '20000000-0000-4000-8000-000000000001';

Map<String, dynamic> trialPayload({bool available = true, int? expires}) => {
  'state': available ? 'available' : 'unavailable',
  'candidate_version': available ? 'rf-memory-web-v1' : null,
  'expires_at_ms': available
      ? expires ?? DateTime.now().millisecondsSinceEpoch + 60000
      : null,
  'texts': <String, dynamic>{
    'title': 'Automatisk föremålsmask – ägarprov',
    'description':
        'Diagnostiskt prov i fem minuter. Masken har kvar kända fel.',
    'start': 'Prova automatisk föremålsmask',
    'stop': 'Återgå till vanlig bakgrundseffekt',
    'preparing': 'Förbereder automatisk föremålsmask…',
    'active': 'Automatisk föremålsmask är vald för detta ägarprov.',
    'failed': 'Ägarprovet kunde inte starta. Vanlig kamera är tillgänglig.',
    'expired': 'Ägarprovet har avslutats. Välj det igen för ett nytt prov.',
  },
};

AutomaticMaskOwnerTrialSurface trialSurface({bool available = true}) =>
    AutomaticMaskOwnerTrialSurface.fromJson(
      trialPayload(available: available),
      classroomId: trialClassroom,
    );

class TrialRig {
  TrialRig({this.available = true}) {
    controller = AutomaticMaskOwnerTrialController(
      classroomId: trialClassroom,
      fetch: () async {
        events.add('authority');
        return trialSurface(available: available);
      },
      ensureWarning: () async {
        events.add('warning');
        if (warningFails) throw StateError('warning_unavailable');
      },
      ensureDiagnosticsV2: () async {
        events.add('diagnostics-v2');
        if (preflightFails) throw StateError('preflight_unavailable');
      },
      prepare: (selection) async {
        events.add('prepare');
        await holdPreparation?.future;
      },
      cancelPreparation: () => events.add('cancel'),
      revoke: () => events.add('revoke'),
      store: store,
      isCurrent: () => current,
      applySelection: (selection, isCurrent) async {
        events.add('release');
        store.current = selection;
        events.add(selection == null ? 'standard' : 'candidate');
        await holdApply?.future;
        if (!isCurrent()) throw StateError('owner_trial_superseded');
        if (applyFails) throw StateError('controlled_failure');
      },
      expireEffect: () async => events.add('raw-fallback'),
    );
  }
  bool available;
  bool warningFails = false;
  bool preflightFails = false;
  bool current = true;
  bool applyFails = false;
  Completer<void>? holdPreparation;
  Completer<void>? holdApply;
  final store = AutomaticMaskTrialSelectionStore();
  final events = <String>[];
  late final AutomaticMaskOwnerTrialController controller;
}

void main() {
  test(
    'repository binds authenticated read to requested classroom and rejects late scope',
    () async {
      final pending = Completer<ResponseBody>();
      final reached = Completer<void>();
      String? requestedPath;
      var current = true;
      final client = ApiClient(
        baseUrl: 'https://api.test',
        tokenStorage: _Tokens(),
      );
      client.raw.httpClientAdapter = _Adapter((options) {
        requestedPath = options.path;
        reached.complete();
        return pending.future;
      });
      final repository = AutomaticMaskOwnerTrialRepository(
        client,
        isCurrent: () => current,
      );
      addTearDown(repository.dispose);
      final request = repository.fetch(trialClassroom);
      await reached.future;
      expect(
        requestedPath,
        '/studio/classrooms/$trialClassroom/video-effects/owner-trial',
      );
      current = false;
      pending.complete(
        ResponseBody.fromString(
          jsonEncode(trialPayload()),
          200,
          headers: {
            Headers.contentTypeHeader: ['application/json'],
          },
        ),
      );
      await expectLater(request, throwsStateError);
    },
  );

  test(
    'model choice changes only after acknowledged old processor release',
    () async {
      final store = AutomaticMaskTrialSelectionStore();
      final selection = trialSurface().selection!;
      final released = Completer<void>();
      var restores = 0;
      final operation = rebindAutomaticMaskTrial(
        selection: selection,
        store: store,
        isCurrent: () => true,
        release: () => released.future,
        restore: () async {
          restores++;
        },
      );
      expect(store.current, isNull);
      expect(restores, 0);
      released.complete();
      await operation;
      expect(identical(store.current, selection), isTrue);
      expect(restores, 1);
    },
  );

  test(
    'auth change while release waits cannot create a new candidate',
    () async {
      final store = AutomaticMaskTrialSelectionStore();
      final released = Completer<void>();
      var current = true;
      var restored = false;
      final operation = rebindAutomaticMaskTrial(
        selection: trialSurface().selection!,
        store: store,
        isCurrent: () => current,
        release: () => released.future,
        restore: () async {
          restored = true;
        },
      );
      current = false;
      released.complete();
      await expectLater(operation, throwsStateError);
      expect(store.current, isNull);
      expect(restored, isFalse);
    },
  );
  test('only bounded known projection can select a candidate', () {
    expect(trialSurface().selection!.candidateVersion, 'rf-memory-web-v1');
    expect(trialSurface(available: false).selection, isNull);
    final invalid = [
      {...trialPayload(), 'candidate_version': 'unknown'},
      {...trialPayload(), 'expires_at_ms': 1},
      {
        ...trialPayload(),
        'expires_at_ms': DateTime.now().millisecondsSinceEpoch + 600000,
      },
      {...trialPayload(), 'owner': true},
      {...trialPayload(), 'state': 'unavailable'},
    ];
    for (final payload in invalid) {
      expect(
        () => AutomaticMaskOwnerTrialSurface.fromJson(
          payload,
          classroomId: trialClassroom,
        ),
        throwsFormatException,
      );
    }
  });

  test('unknown and revoked authority never prepare or select', () async {
    final rig = TrialRig(available: false);
    addTearDown(rig.controller.dispose);
    await rig.controller.initialize();
    expect(rig.controller.state.visible, isFalse);
    await rig.controller.start();
    expect(rig.events, ['authority', 'authority']);
    expect(rig.store.current, isNull);
  });

  test(
    'fresh authority and warning precede preparation and released rebind',
    () async {
      final rig = TrialRig();
      addTearDown(rig.controller.dispose);
      await rig.controller.initialize();
      await rig.controller.start();
      expect(rig.events, [
        'authority',
        'authority',
        'warning',
        'diagnostics-v2',
        'prepare',
        'release',
        'candidate',
      ]);
      expect(rig.controller.state.selected, isTrue);
      expect(rig.store.current!.classroomId, trialClassroom);
      await rig.controller.stop();
      expect(rig.events.sublist(7), ['release', 'standard', 'cancel']);
      expect(rig.controller.state.selected, isFalse);
      expect(rig.store.current, isNull);
    },
  );

  test('missing actual room warning blocks candidate load', () async {
    final rig = TrialRig()..warningFails = true;
    addTearDown(rig.controller.dispose);
    await rig.controller.initialize();
    await rig.controller.start();
    expect(rig.events, ['authority', 'authority', 'warning']);
    expect(rig.controller.state.selected, isFalse);
    expect(rig.controller.state.message, contains('kunde inte starta'));
  });

  test(
    'missing strict preflight v2 blocks candidate load after warning',
    () async {
      final rig = TrialRig()..preflightFails = true;
      addTearDown(rig.controller.dispose);
      await rig.controller.initialize();
      await rig.controller.start();
      expect(rig.events, [
        'authority',
        'authority',
        'warning',
        'diagnostics-v2',
      ]);
      expect(rig.controller.state.selected, isFalse);
      expect(rig.events, isNot(contains('prepare')));
    },
  );

  test(
    'authority revoked after displayed choice prevents model preparation',
    () async {
      final rig = TrialRig();
      addTearDown(rig.controller.dispose);
      await rig.controller.initialize();
      rig.available = false;
      await rig.controller.start();
      expect(rig.events, ['authority', 'authority']);
      expect(rig.controller.state.visible, isFalse);
    },
  );

  test('late preparation after dispose never binds a candidate', () async {
    final rig = TrialRig()..holdPreparation = Completer<void>();
    await rig.controller.initialize();
    final start = rig.controller.start();
    await Future<void>.delayed(Duration.zero);
    expect(rig.events.last, 'prepare');
    rig.controller.dispose();
    rig.holdPreparation!.complete();
    await start;
    expect(rig.events, isNot(contains('candidate')));
    expect(rig.store.current, isNull);
  });

  test(
    'auth invalidation while preparation runs never binds old choice',
    () async {
      final rig = TrialRig()..holdPreparation = Completer<void>();
      addTearDown(rig.controller.dispose);
      await rig.controller.initialize();
      final start = rig.controller.start();
      await Future<void>.delayed(Duration.zero);
      rig.current = false;
      rig.holdPreparation!.complete();
      await start;
      expect(rig.events, isNot(contains('candidate')));
      expect(rig.store.current, isNull);
    },
  );

  test(
    'expired selection revokes and enters existing raw fallback once',
    () async {
      final rig = TrialRig();
      addTearDown(rig.controller.dispose);
      await rig.controller.initialize();
      await rig.controller.start();
      await rig.controller.expire();
      await rig.controller.expire();
      expect(rig.store.current, isNull);
      expect(rig.events.where((e) => e == 'raw-fallback'), hasLength(1));
      expect(rig.controller.state.selected, isFalse);
      expect(rig.controller.state.message, contains('avslutats'));
    },
  );

  test(
    'failed rebind revokes its candidate and retains failure status',
    () async {
      final rig = TrialRig()..applyFails = true;
      addTearDown(rig.controller.dispose);
      await rig.controller.initialize();
      await rig.controller.start();
      expect(rig.store.current, isNull);
      expect(rig.events, contains('revoke'));
      expect(rig.controller.state.selected, isFalse);
    },
  );

  test(
    'periodic authority check revokes without extending the selection',
    () async {
      final rig = TrialRig();
      addTearDown(rig.controller.dispose);
      await rig.controller.initialize();
      await rig.controller.start();
      final expiry = rig.store.current!.expiresAtMs;
      await rig.controller.checkAuthority();
      expect(rig.store.current!.expiresAtMs, expiry);
      rig.available = false;
      await rig.controller.checkAuthority();
      expect(rig.store.current, isNull);
      expect(rig.events, contains('raw-fallback'));
      expect(rig.controller.state.selected, isFalse);
    },
  );

  test('disposed late rebind cannot revoke a newer classroom choice', () async {
    final rig = TrialRig()..holdApply = Completer<void>();
    await rig.controller.initialize();
    final start = rig.controller.start();
    await Future<void>.delayed(Duration.zero);
    expect(rig.events, contains('candidate'));
    rig.controller.dispose();
    final revocations = rig.events.where((event) => event == 'revoke').length;
    final newer = trialSurface().selection!;
    rig.store.current = newer;
    rig.holdApply!.complete();
    await start;
    expect(identical(rig.store.current, newer), isTrue);
    expect(rig.events.where((event) => event == 'revoke').length, revocations);
  });

  test('same raw track reprocessing keeps the prepared choice', () async {
    final rig = TrialRig();
    addTearDown(rig.controller.dispose);
    final track = Object();
    rig.controller.observeMediaContext(
      rawTrackIdentity: track,
      cameraEnabled: true,
      transportInterrupted: false,
    );
    await rig.controller.initialize();
    await rig.controller.start();
    rig.controller.observeMediaContext(
      rawTrackIdentity: track,
      cameraEnabled: true,
      transportInterrupted: false,
    );
    expect(rig.controller.state.selected, isTrue);
    expect(rig.events, isNot(contains('revoke')));
  });

  for (final boundary in ['mute', 'replacement', 'release', 'reconnect']) {
    test(
      '$boundary clears the factory choice before raw recovery awaits',
      () async {
        final rig = TrialRig();
        addTearDown(rig.controller.dispose);
        final track = Object();
        rig.controller.observeMediaContext(
          rawTrackIdentity: track,
          cameraEnabled: true,
          transportInterrupted: false,
        );
        await rig.controller.initialize();
        await rig.controller.start();
        rig.controller.observeMediaContext(
          rawTrackIdentity: boundary == 'replacement'
              ? Object()
              : boundary == 'release'
              ? null
              : track,
          cameraEnabled: boundary != 'mute',
          transportInterrupted: boundary == 'reconnect',
        );
        expect(rig.store.current, isNull);
        expect(rig.events.where((event) => event == 'revoke'), hasLength(1));
        await Future<void>.delayed(Duration.zero);
        expect(rig.controller.state.selected, isFalse);
      },
    );
  }

  test(
    'first camera capture after preparation keeps the selected worker',
    () async {
      final rig = TrialRig();
      addTearDown(rig.controller.dispose);
      rig.controller.observeMediaContext(
        rawTrackIdentity: null,
        cameraEnabled: false,
        transportInterrupted: false,
      );
      await rig.controller.initialize();
      await rig.controller.start();
      rig.controller.observeMediaContext(
        rawTrackIdentity: Object(),
        cameraEnabled: true,
        transportInterrupted: false,
      );
      expect(rig.controller.state.selected, isTrue);
      expect(rig.store.current, isNotNull);
    },
  );

  test(
    'camera replacement during preparation prevents a late rebind',
    () async {
      final rig = TrialRig()..holdPreparation = Completer<void>();
      addTearDown(rig.controller.dispose);
      rig.controller.observeMediaContext(
        rawTrackIdentity: Object(),
        cameraEnabled: true,
        transportInterrupted: false,
      );
      await rig.controller.initialize();
      final start = rig.controller.start();
      await Future<void>.delayed(Duration.zero);
      rig.controller.observeMediaContext(
        rawTrackIdentity: Object(),
        cameraEnabled: true,
        transportInterrupted: false,
      );
      expect(rig.controller.state.busy, isFalse);
      rig.holdPreparation!.complete();
      await start;
      expect(rig.events, isNot(contains('candidate')));
      expect(rig.store.current, isNull);
    },
  );

  test('ordinary Camera selection clears a consumed prepared worker', () async {
    final rig = TrialRig();
    addTearDown(rig.controller.dispose);
    await rig.controller.initialize();
    await rig.controller.start();
    rig.controller.observeProcessingStopped();
    expect(rig.store.current, isNull);
    await Future<void>.delayed(Duration.zero);
    expect(rig.controller.state.selected, isFalse);
  });

  test('late old preparation cannot cancel a new camera preparation', () async {
    final oldPreparation = Completer<void>();
    final newPreparation = Completer<void>();
    final rig = TrialRig()..holdPreparation = oldPreparation;
    addTearDown(rig.controller.dispose);
    rig.controller.observeMediaContext(
      rawTrackIdentity: Object(),
      cameraEnabled: true,
      transportInterrupted: false,
    );
    await rig.controller.initialize();
    final oldStart = rig.controller.start();
    await Future<void>.delayed(Duration.zero);
    rig.controller.observeMediaContext(
      rawTrackIdentity: Object(),
      cameraEnabled: true,
      transportInterrupted: false,
    );
    rig.holdPreparation = newPreparation;
    final newStart = rig.controller.start();
    await Future<void>.delayed(Duration.zero);
    final cancellations = rig.events.where((event) => event == 'cancel').length;
    oldPreparation.complete();
    await oldStart;
    expect(rig.controller.state.busy, isTrue);
    expect(
      rig.events.where((event) => event == 'cancel').length,
      cancellations,
    );
    newPreparation.complete();
    await newStart;
    expect(rig.controller.state.selected, isTrue);
  });

  test('another classroom selection cannot be silently replaced', () async {
    final rig = TrialRig();
    addTearDown(rig.controller.dispose);
    final other = AutomaticMaskTrialSelection(
      candidateVersion: 'rf-memory-web-v1',
      classroomId: 'other',
      expiresAtMs: DateTime.now().millisecondsSinceEpoch + 60000,
    );
    rig.store.current = other;
    await rig.controller.initialize();
    await rig.controller.start();
    expect(identical(rig.store.current, other), isTrue);
    expect(rig.events, isNot(contains('prepare')));
  });
}

class _Tokens extends TokenStorage {
  @override
  Future<String?> readAccessToken() async => null;
}

class _Adapter implements HttpClientAdapter {
  _Adapter(this.handler);
  final Future<ResponseBody> Function(RequestOptions) handler;
  @override
  void close({bool force = false}) {}
  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<List<int>>? requestStream,
    Future<void>? cancelFuture,
  ) => handler(options);
}
