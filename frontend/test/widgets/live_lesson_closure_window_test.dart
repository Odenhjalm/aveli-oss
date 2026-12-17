import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/classrooms/data/live_lesson_closure_window.dart';
import 'package:aveli/features/classrooms/data/live_lesson_closure_window_repository.dart';
import 'package:aveli/features/classrooms/presentation/live_lesson_closure_window.dart';


const _gatheringId = '990cc0aa-8b49-5de0-ad02-34150a773d51';

const ClosureWindowText _text = ClosureWindowText(<String, String>{
  ClosureWindowTextIds.title: 'TITLE',
  ClosureWindowTextIds.intro: 'INTRO',
  ClosureWindowTextIds.empty: 'EMPTY',
  ClosureWindowTextIds.notPromotable: 'NOT_PROMOTABLE',
  ClosureWindowTextIds.save: 'SAVE',
  ClosureWindowTextIds.dismiss: 'DISMISS',
  ClosureWindowTextIds.removedTitle: 'REMOVED_TITLE',
  ClosureWindowTextIds.removedBody: 'REMOVED_BODY',
  ClosureWindowTextIds.expiredBody: 'EXPIRED_BODY',
  ClosureWindowTextIds.savedNone: 'SAVED_NONE',
  ClosureWindowTextIds.savedOne: 'SAVED_ONE',
  ClosureWindowTextIds.savedMany: 'SAVED_MANY',
  ClosureWindowTextIds.failed: 'FAILED',
});

ClosureWindowItem _item(String id, {bool promotable = true, String? body}) {
  return ClosureWindowItem(
    messageId: id,
    messageSequence: int.parse(id.substring(id.length - 1)),
    promotable: promotable,
    authorDisplayName: 'Deltagare',
    messageBody: body ?? 'reflektion $id',
  );
}

class _FakeRepository implements LiveLessonClosureWindowRepository {
  _FakeRepository({required this.reads, this.saveResult});

  final List<ClosureWindow> reads;
  final ClosureWindowSaveResult? saveResult;

  int readCount = 0;
  int openCount = 0;
  List<String>? savedMessageIds;
  Object? throwOnRead;

  int failOpens = 0;

  @override
  Future<ClosureWindow> readWindow({required String gatheringId}) async {
    if (throwOnRead != null) throw throwOnRead!;
    final index = readCount < reads.length ? readCount : reads.length - 1;
    readCount += 1;
    return reads[index];
  }

  @override
  Future<ClosureWindow> openWindow({required String gatheringId}) async {
    openCount += 1;
    if (throwOnRead != null) throw throwOnRead!;
    if (failOpens > 0) {
      failOpens -= 1;
      throw StateError('transient');
    }
    final index = readCount < reads.length ? readCount : reads.length - 1;
    readCount += 1;
    return reads[index];
  }

  @override
  Future<ClosureWindowSaveResult> save({
    required String gatheringId,
    required List<String> savedMessageIds,
  }) async {
    this.savedMessageIds = savedMessageIds;
    return saveResult ??
        ClosureWindowSaveResult(
          savedCount: savedMessageIds.length,
          contentsRemoved: true,
        );
  }
}

Future<void> _pump(
  WidgetTester tester,
  _FakeRepository repository, {
  VoidCallback? onFinished,
}) async {
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        liveLessonClosureWindowRepositoryProvider.overrideWithValue(repository),
      ],
      child: MaterialApp(
        home: Scaffold(
          body: LiveLessonClosureWindow(
            gatheringId: _gatheringId,
            onFinished: onFinished,
          ),
        ),
      ),
    ),
  );
  await tester.pumpAndSettle();
}

Future<void> _pumpMount(
  WidgetTester tester,
  _FakeRepository repository, {
  required String liveState,
  String? gatheringId = _gatheringId,
}) async {
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        liveLessonClosureWindowRepositoryProvider.overrideWithValue(
          repository,
        ),
      ],
      child: MaterialApp(
        home: Scaffold(
          body: LiveLessonClosureWindowMount(
            liveState: liveState,
            gatheringId: gatheringId,
          ),
        ),
      ),
    ),
  );
  await tester.pumpAndSettle();
}


void main() {
  testWidgets('lists the selectable messages, including one that cannot be saved', (
    tester,
  ) async {
    final repository = _FakeRepository(
      reads: [
        ClosureWindow(
          gatheringId: _gatheringId,
          state: ClosureWindowState.offered,
          text: _text,
          items: [
            _item('msg-1'),
            _item('msg-2'),
            _item('msg-3', promotable: false),
          ],
          targetClassroomId: 'classroom-1',
        ),
      ],
    );

    await _pump(tester, repository);

    expect(find.byKey(closureWindowItemKey('msg-1')), findsOneWidget);
    expect(find.byKey(closureWindowItemKey('msg-2')), findsOneWidget);
    expect(find.byKey(closureWindowItemKey('msg-3')), findsOneWidget);

    expect(find.byType(CheckboxListTile), findsNWidgets(2));
    expect(find.text('NOT_PROMOTABLE'), findsOneWidget);

    expect(find.text('INTRO'), findsOneWidget);
  });

  testWidgets('saving submits exactly what was ticked and reports the outcome', (
    tester,
  ) async {
    final offered = ClosureWindow(
      gatheringId: _gatheringId,
      state: ClosureWindowState.offered,
          text: _text,
      items: [_item('msg-1'), _item('msg-2'), _item('msg-3', promotable: false)],
    );
    final repository = _FakeRepository(
      reads: [offered, offered],
      saveResult: const ClosureWindowSaveResult(
        savedCount: 1,
        contentsRemoved: true,
      ),
    );

    await _pump(tester, repository);

    final disabled = tester.widget<FilledButton>(
      find.byKey(closureWindowSaveKey),
    );
    expect(disabled.onPressed, isNull);
    expect(find.text('SAVE'), findsOneWidget);

    await tester.tap(find.byKey(closureWindowItemKey('msg-2')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(closureWindowSaveKey));
    await tester.pumpAndSettle();

    expect(repository.savedMessageIds, <String>['msg-2']);

    expect(find.byKey(closureWindowSummaryKey), findsOneWidget);
    expect(find.text('SAVED_ONE'), findsOneWidget);
  });

  testWidgets('a teacher who dismisses and returns is offered the window again', (
    tester,
  ) async {
    ClosureWindow offered() => ClosureWindow(
      gatheringId: _gatheringId,
      state: ClosureWindowState.offered,
      items: [_item('msg-1')],
      text: _text,
    );

    final first = _FakeRepository(reads: [offered()]);
    await _pumpMount(tester, first, liveState: 'ended');
    expect(find.byKey(closureWindowKey), findsOneWidget);

    await tester.tapAt(const Offset(10, 10));
    await tester.pumpAndSettle();
    expect(find.byKey(closureWindowKey), findsNothing);
    expect(first.savedMessageIds, isNull);

    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          liveLessonClosureWindowRepositoryProvider.overrideWithValue(first),
        ],
        child: const MaterialApp(home: Scaffold(body: SizedBox.shrink())),
      ),
    );
    await tester.pumpAndSettle();

    final second = _FakeRepository(reads: [offered()]);
    await _pumpMount(tester, second, liveState: 'ended');

    expect(find.byKey(closureWindowKey), findsOneWidget);
    expect(find.byKey(closureWindowItemKey('msg-1')), findsOneWidget);
    expect(second.openCount, 1);
  });

  testWidgets('dismissal is a complete answer — no confirmation, no second chance', (
    tester,
  ) async {
    var finished = 0;
    final repository = _FakeRepository(
      reads: [
        ClosureWindow(
          gatheringId: _gatheringId,
          state: ClosureWindowState.offered,
          text: _text,
          items: [_item('msg-1')],
        ),
      ],
    );

    await _pump(tester, repository, onFinished: () => finished += 1);

    await tester.tap(find.byKey(closureWindowDismissKey));
    await tester.pumpAndSettle();

    expect(finished, 1);
    expect(repository.savedMessageIds, isNull);
    expect(find.textContaining('Är du säker'), findsNothing);
    expect(find.textContaining('Vill du'), findsNothing);
  });

  testWidgets('a teacher arriving after removal is told so, not shown an empty list', (
    tester,
  ) async {
    final repository = _FakeRepository(
      reads: [
        const ClosureWindow(
          gatheringId: _gatheringId,
          state: ClosureWindowState.alreadyRemoved,
          text: _text,
        ),
      ],
    );

    await _pump(tester, repository);

    expect(find.byKey(closureWindowRemovedKey), findsOneWidget);
    expect(find.text('REMOVED_BODY'), findsOneWidget);
    expect(find.byKey(closureWindowListKey), findsNothing);
    expect(find.byKey(closureWindowSaveKey), findsNothing);
  });

  testWidgets(
    'expiry between opening and submitting is explained, not surfaced as an error',
    (tester) async {
      final repository = _FakeRepository(
        reads: [
          ClosureWindow(
            gatheringId: _gatheringId,
            state: ClosureWindowState.offered,
          text: _text,
            items: [_item('msg-1'), _item('msg-2')],
          ),
          const ClosureWindow(
            gatheringId: _gatheringId,
            state: ClosureWindowState.alreadyRemoved,
            text: _text,
          ),
        ],
      );

      await _pump(tester, repository);
      await tester.tap(find.byKey(closureWindowItemKey('msg-1')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(closureWindowSaveKey));
      await tester.pumpAndSettle();

      expect(repository.savedMessageIds, isNull);
      expect(repository.readCount, 2);

      expect(find.byKey(closureWindowExpiredKey), findsOneWidget);
      expect(find.text('EXPIRED_BODY'), findsOneWidget);
    },
  );

  testWidgets('a lesson nobody wrote in closes without asking anything', (
    tester,
  ) async {
    final repository = _FakeRepository(
      reads: [
        const ClosureWindow(
          gatheringId: _gatheringId,
          state: ClosureWindowState.noConversation,
          text: _text,
        ),
      ],
    );

    await _pump(tester, repository);

    expect(find.byKey(closureWindowSaveKey), findsNothing);
    expect(find.byKey(closureWindowSummaryKey), findsOneWidget);
  });

  test('the surface originates no copy', () {
    final source = File(
      'lib/features/classrooms/presentation/live_lesson_closure_window.dart',
    ).readAsStringSync();
    final literals = RegExp("'[^']*'").allMatches(source).map((m) => m.group(0)!);
    for (final literal in literals) {
      expect(
        literal.contains(RegExp('[åäöÅÄÖ]')),
        isFalse,
        reason: 'no Swedish literal may live in the surface: $literal',
      );
    }
  });

  testWidgets('the mount opens the window when the lesson has ended', (
    tester,
  ) async {
    final repository = _FakeRepository(
      reads: [
        ClosureWindow(
          gatheringId: _gatheringId,
          state: ClosureWindowState.offered,
          text: _text,
          items: [_item('msg-1')],
        ),
      ],
    );

    await _pumpMount(tester, repository, liveState: 'ended');

    expect(find.byKey(closureWindowKey), findsOneWidget);
    expect(find.byKey(closureWindowItemKey('msg-1')), findsOneWidget);
  });

  testWidgets('no selection surface exists while the lesson is running', (
    tester,
  ) async {
    for (final state in <String>['live', 'ending', 'opening', 'scheduled']) {
      final repository = _FakeRepository(
        reads: [
          ClosureWindow(
            gatheringId: _gatheringId,
            state: ClosureWindowState.offered,
          text: _text,
            items: [_item('msg-1')],
          ),
        ],
      );
      await _pumpMount(tester, repository, liveState: state);
      expect(
        find.byKey(closureWindowKey),
        findsNothing,
        reason: 'no window may open in state $state',
      );
      expect(repository.openCount, 0, reason: 'nothing opened in state $state');
    }
  });

  testWidgets('the mount opens once — dismissing is not undone by a rebuild', (
    tester,
  ) async {
    final repository = _FakeRepository(
      reads: [
        ClosureWindow(
          gatheringId: _gatheringId,
          state: ClosureWindowState.offered,
          text: _text,
          items: [_item('msg-1')],
        ),
      ],
    );

    await _pumpMount(tester, repository, liveState: 'ended');
    expect(find.byKey(closureWindowKey), findsOneWidget);

    await tester.tapAt(const Offset(10, 10));
    await tester.pumpAndSettle();
    expect(find.byKey(closureWindowKey), findsNothing);

    await tester.pump();
    await tester.pumpAndSettle();
    expect(find.byKey(closureWindowKey), findsNothing);
  });

  testWidgets('the mount opens nothing when nothing is offered', (tester) async {
    var index = 0;
    for (final state in <ClosureWindowState>[
      ClosureWindowState.notOffered,
      ClosureWindowState.noConversation,
      ClosureWindowState.alreadyRemoved,
    ]) {
      index += 1;
      final gatheringId = 'gathering-not-offered-$index';
      final repository = _FakeRepository(
        reads: [ClosureWindow(gatheringId: gatheringId, state: state, text: _text)],
      );
      await _pumpMount(
        tester,
        repository,
        liveState: 'ended',
        gatheringId: gatheringId,
      );
      expect(
        find.byKey(closureWindowKey),
        findsNothing,
        reason: 'no window may open for $state',
      );
      expect(repository.openCount, 1, reason: 'it still asked, for $state');
    }
  });

  testWidgets('a failed read opens nothing rather than an error dialog', (
    tester,
  ) async {
    final repository = _FakeRepository(reads: const <ClosureWindow>[])
      ..throwOnRead = StateError('offline');

    await _pumpMount(tester, repository, liveState: 'ended');
    await tester.pump(const Duration(seconds: 3));
    await tester.pump(const Duration(seconds: 3));
    await tester.pumpAndSettle();

    expect(repository.openCount, 3);
    expect(find.byKey(closureWindowKey), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('the mount does nothing without a gathering', (tester) async {
    final repository = _FakeRepository(
      reads: [
        const ClosureWindow(
          gatheringId: _gatheringId,
          state: ClosureWindowState.offered,
          text: _text,
        ),
      ],
    );

    await _pumpMount(tester, repository, liveState: 'ended', gatheringId: null);

    expect(find.byKey(closureWindowKey), findsNothing);
    expect(repository.openCount, 0);
  });

  testWidgets('a transient failure is retried quietly and the window still opens', (
    tester,
  ) async {
    final repository = _FakeRepository(
      reads: [
        ClosureWindow(
          gatheringId: _gatheringId,
          state: ClosureWindowState.offered,
          text: _text,
          items: [_item('msg-1')],
        ),
      ],
    )..failOpens = 2;

    await _pumpMount(tester, repository, liveState: 'ended');
    await tester.pump(const Duration(seconds: 3));
    await tester.pump(const Duration(seconds: 3));
    await tester.pumpAndSettle();

    expect(repository.openCount, 3);
    expect(find.byKey(closureWindowKey), findsOneWidget);
  });
}
