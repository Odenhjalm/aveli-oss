import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';
import 'package:file_picker/file_picker.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/features/payments/data/seller_directory_repository.dart';
import 'package:aveli/features/payments/presentation/seller_listing_choice.dart';
import 'seller_directory_test.dart';

class ChoiceFake extends DirectoryFake {
  String choice = 'unset', revision = 'server-revision';
  bool current = true, canChoose = true, canWithdraw = true, canExport = false;
  final exportCalls = <String?>[];
  Future<SellerListingExportPage> Function(String?)? onExport;
  int bootstrapReads = 0, saveFailures = 0, withdrawFailures = 0;
  Completer<void>? savePending, withdrawalPending;
  final saves = <Map<String, dynamic>>[], withdrawals = <String>[];
  @override
  Future<SellerListingChoice> listingChoice() async {
    choiceReads++;
    return SellerListingChoice({
      'choice': choice,
      'revision': revision,
      'notice_version': 'dpp.seller-listing.v1',
      'notice_is_current': current,
      'actions': [if (canChoose) 'choose_listing', if (canWithdraw) 'withdraw'],
    }, directoryTexts);
  }

  @override
  Future<SellerDirectoryBootstrap> bootstrap() async {
    bootstrapReads++;
    return SellerDirectoryBootstrap(
      [if (canWithdraw) 'withdraw', if (canExport) 'export'],
      listingTexts,
    );
  }

  @override
  Future<SellerListingExportPage> listingExportPage({String? cursor}) async {
    exportCalls.add(cursor);
    if (onExport != null) return onExport!(cursor);
    return exportPage([exportItem(1)]);
  }

  @override
  Future<void> saveChoice({
    required String commandId,
    required String revision,
    required String choice,
    required String noticeVersion,
  }) async {
    saves.add({
      'command_id': commandId,
      'expected_revision': revision,
      'choice': choice,
      'notice_version': noticeVersion,
    });
    if (savePending != null) await savePending!.future;
    if (saveFailures-- > 0) throw StateError('network');
    this.choice = choice;
    this.revision = 'next-revision';
    current = true;
  }

  @override
  Future<void> withdraw({required String commandId}) async {
    withdrawals.add(commandId);
    if (withdrawalPending != null) await withdrawalPending!.future;
    if (withdrawFailures-- > 0) throw StateError('network');
  }
}

Future<void> mountChoice(
  WidgetTester tester,
  ChoiceFake repo,
  Widget child,
) async {
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        sellerDirectoryRepositoryProvider.overrideWithValue(repo),
        sellerVisibilityPresentationProvider.overrideWith(
          (ref) => ref.watch(sellerDirectoryRepositoryProvider).bootstrap(),
        ),
      ],
      child: directoryApp(child),
    ),
  );
  await tester.pumpAndSettle();
}


final listingTexts = <String, String>{
  ...directoryTexts,
  'marketplace.export.action': 'Hämta mina listval',
  'marketplace.export.loading': 'Hämtar…',
  'marketplace.export.ready': 'Dina listval är klara att sparas.',
  'marketplace.export.save': 'Spara fil',
  'marketplace.export.failed': 'Listvalen kunde inte hämtas. Försök igen.',
  'marketplace.export.save_failed': 'Filen kunde inte sparas. Försök igen.',
};

String exportId(int value) =>
    '00000000-0000-4000-8000-' + value.toString().padLeft(12, '0');

Map<String, dynamic> exportItem(int id, {bool retained = true}) => {
  'command_id': exportId(id),
  'operation': 'listing_choice_save',
  'result': 'saved',
  'recorded_at': '2026-12-13T10:00:00Z',
  'revision': exportId(id + 1000),
  'choice': retained ? 'yes' : null,
  'notice_version': retained ? 'dpp.seller-listing.v1' : null,
  'decided_at': retained ? '2026-12-13T10:00:00Z' : null,
  'content_retained': retained,
};

Map<String, dynamic> exportData(
  List<Map<String, dynamic>> items, {
  String? nextCursor,
  int attempt = 9999,
}) => {
  'export_ref': exportId(attempt),
  'exported_at': '2026-12-13T12:00:00Z',
  'file_name': 'aveli-saljarlista-2026-12-13.json',
  'items': items,
  'next_cursor': nextCursor,
};

SellerListingExportPage exportPage(
  List<Map<String, dynamic>> items, {
  String? nextCursor,
  int attempt = 9999,
}) => SellerListingExportPage(
  exportData(items, nextCursor: nextCursor, attempt: attempt),
  listingTexts,
);

class ExportSaveFake extends FilePicker {
  final saved = <Map<String, dynamic>>[];
  Completer<String?>? pending;
  bool fail = false;

  @override
  Future<String?> saveFile({
    String? dialogTitle,
    String? fileName,
    String? initialDirectory,
    FileType type = FileType.any,
    List<String>? allowedExtensions,
    Uint8List? bytes,
    bool lockParentWindow = false,
  }) async {
    saved.add({
      'file_name': fileName,
      'bytes': Uint8List.fromList(bytes!),
    });
    if (pending != null) return pending!.future;
    if (fail) throw StateError('system save failed');
    return null; // A cancelled chooser, or a browser-managed download.
  }
}

Future<ProviderContainer> mountMovingPrivacy(
  WidgetTester tester,
  StateProvider<SellerDirectoryRepository> active,
) async {
  final container = ProviderContainer(
    overrides: [
      sellerDirectoryRepositoryProvider.overrideWith((ref) => ref.watch(active)),
      sellerVisibilityPresentationProvider.overrideWith(
        (ref) => ref.watch(sellerDirectoryRepositoryProvider).bootstrap(),
      ),
    ],
  );
  addTearDown(container.dispose);
  await tester.pumpWidget(
    UncontrolledProviderScope(
      container: container,
      child: directoryApp(const SellerVisibilityPage()),
    ),
  );
  await tester.pumpAndSettle();
  return container;
}

void main() {

  late ExportSaveFake picker;
  FilePicker? previousPicker;
  setUpAll(() {
    try {
      previousPicker = FilePicker.platform;
    } on Object {
    }
  });
  setUp(() {
    picker = ExportSaveFake();
    FilePicker.platform = picker;
  });
  tearDownAll(() {
    if (previousPicker != null) FilePicker.platform = previousPicker!;
  });

  test('Personal export uses the privacy GET for the first 100 items and the next page', () async {
    final requests = <RequestOptions>[];
    final dio = Dio()..interceptors.add(InterceptorsWrapper(
      onRequest: (r, h) {
        requests.add(r);
        final second = r.queryParameters['cursor'] != null;
        h.resolve(Response(
          requestOptions: r,
          statusCode: 200,
          data: directoryEnvelope(exportData(
            second
                ? [exportItem(101, retained: false)]
                : [
                    for (var i = 1; i <= 100; i++)
                      {...exportItem(i), 'request_hmac': 'never-export', 'email': 'demo-e4374e1@example.invalid'},
                  ],
            nextCursor: second ? null : 'sealed-cursor',
          )),
        ));
      },
    ));
    final repo = SellerDirectoryRepository(dio);
    final collector = SellerListingExportCollector();
    collector.add(await repo.listingExportPage());
    expect(collector.finish, throwsFormatException);
    collector.add(await repo.listingExportPage(cursor: collector.nextCursor));
    final file = collector.finish();
    expect(requests.map((r) => (r.method, r.path)), [
      ('GET', '/marketplace/me/listing-choice/export'),
      ('GET', '/marketplace/me/listing-choice/export'),
    ]);
    expect(requests.first.queryParameters, isEmpty);
    expect(requests.last.queryParameters, {'cursor': 'sealed-cursor'});
    expect(requests.every((r) => r.data == null), isTrue);
    expect(file.data['items'], hasLength(101));
    final last = (file.data['items'] as List).last as Map;
    expect(last['choice'], isNull);
    expect(last['notice_version'], isNull);
    expect(last['decided_at'], isNull);
    expect(last['revision'], exportId(1101));
    expect(jsonEncode(file.data), isNot(contains('request_hmac')));
    expect(jsonEncode(file.data), isNot(contains('demo-e4374e1@example.invalid')));
  });

  test('A page mismatch, repeated cursor or prohibited content prevents export', () {
    for (final change in [
      {'export_ref': exportId(1234)},
      {'exported_at': '2026-12-13T12:01:00Z'},
      {'file_name': 'aveli-saljarlista-2026-12-14.json'},
      {'next_cursor': 'first-cursor'},
      {'items': [exportItem(1)]},
    ]) {
      final collector = SellerListingExportCollector()
        ..add(exportPage([exportItem(1)], nextCursor: 'first-cursor'));
      final next = SellerListingExportPage({
        ...exportData([exportItem(2)]),
        ...change,
      }, listingTexts);
      expect(() => collector.add(next), throwsFormatException);
      expect(collector.finish, throwsFormatException);
    }
    for (final bad in [
      {...exportItem(1, retained: false), 'choice': 'yes'},
      {...exportItem(1), 'notice_version': null},
      {...exportItem(1), 'operation': 'listing_choice_withdraw', 'result': 'withdrawn'},
    ]) {
      expect(() => exportPage([bad]), throwsFormatException);
    }
    expect(
      () => exportPage([for (var i = 1; i <= 101; i++) exportItem(i)]),
      throwsFormatException,
    );
    expect(() => SellerListingExportPage({
      ...exportData([]), 'file_name': '../private.json',
    }, listingTexts), throwsFormatException);
  });

  testWidgets('Export hides partial files and reports success only after saving the full JSON', (t) async {
    final second = Completer<SellerListingExportPage>();
    final repo = ChoiceFake()..canChoose = false..canWithdraw = false..canExport = true;
    repo.onExport = (cursor) async => cursor == null
        ? exportPage([exportItem(1)], nextCursor: 'next')
        : second.future;
    await mountChoice(t, repo, const SellerVisibilityPage());
    await t.tap(find.byKey(const Key('listing-export')));
    await t.pump();
    await t.pump();
    expect(repo.exportCalls, [null, 'next']);
    expect(find.byKey(const Key('listing-export-save')), findsNothing);
    expect(picker.saved, isEmpty);
    second.complete(exportPage([exportItem(2, retained: false)]));
    await t.pumpAndSettle();
    expect(find.text('Dina listval är klara att sparas.'), findsOneWidget);
    await directoryClick(t, find.byKey(const Key('listing-export-save')));
    final saved = picker.saved.single;
    expect(saved['file_name'], 'aveli-saljarlista-2026-12-13.json');
    final json = jsonDecode(utf8.decode(saved['bytes'] as Uint8List)) as Map;
    expect((json['items'] as List).map((e) => e['command_id']),
        [exportId(1), exportId(2)]);
    expect(json['next_cursor'], isNull);
    expect(repo.choiceReads, 0);
    expect(repo.withdrawals, isEmpty);
    expect(find.textContaining('har sparats i filen'), findsNothing);
    expect(find.byKey(const Key('listing-export-save')), findsOneWidget);
  });

  testWidgets('Deletion across pages invalidates the export and a retry starts over', (t) async {
    var fail = true, attempt = 100;
    final repo = ChoiceFake()..canExport = true;
    repo.onExport = (cursor) async {
      if (cursor == null) {
        attempt++;
        return exportPage([exportItem(1)], nextCursor: 'next', attempt: attempt);
      }
      if (fail) throw SellerDirectoryRefusal(
        'export_changed',
        'Uppgifterna har ändrats under hämtningen. Börja om för att hämta dina aktuella listval.',
        409,
        listingTexts,
      );
      return exportPage([exportItem(2)], attempt: attempt);
    };
    await mountChoice(t, repo, const SellerVisibilityPage());
    await directoryClick(t, find.byKey(const Key('listing-export')));
    expect(find.textContaining('Uppgifterna har ändrats under hämtningen'), findsOneWidget);
    expect(find.byKey(const Key('listing-export-save')), findsNothing);
    expect(picker.saved, isEmpty);
    fail = false;
    await directoryClick(t, find.byKey(const Key('listing-export')));
    expect(repo.exportCalls, [null, 'next', null, 'next']);
    await directoryClick(t, find.byKey(const Key('listing-export-save')));
    final file = jsonDecode(utf8.decode(picker.saved.single['bytes'] as Uint8List)) as Map;
    expect(file['items'], hasLength(2));
    expect(file['export_ref'], exportId(102));
    expect(repo.choiceReads, 0);
  });

  testWidgets('Switching accounts during pagination discards late content and stops the next page', (t) async {
    final pending = Completer<SellerListingExportPage>();
    final first = ChoiceFake()..canExport = true;
    first.onExport = (cursor) async => cursor == null
        ? exportPage([exportItem(1)], nextCursor: 'next')
        : pending.future;
    final second = ChoiceFake()..canExport = true;
    second.onExport = (_) async => exportPage([exportItem(20)], attempt: 200);
    final active = StateProvider<SellerDirectoryRepository>((ref) => first);
    final container = await mountMovingPrivacy(t, active);
    await t.tap(find.byKey(const Key('listing-export')));
    await t.pump();
    await t.pump();
    expect(first.exportCalls, [null, 'next']);
    container.read(active.notifier).state = second;
    await t.pumpAndSettle();
    pending.complete(exportPage([exportItem(2)], nextCursor: 'another'));
    await t.pumpAndSettle();
    expect(first.exportCalls, [null, 'next']);
    expect(second.exportCalls, isEmpty);
    expect(find.byKey(const Key('listing-export-save')), findsNothing);
    await directoryClick(t, find.byKey(const Key('listing-export')));
    await directoryClick(t, find.byKey(const Key('listing-export-save')));
    final file = jsonDecode(utf8.decode(picker.saved.single['bytes'] as Uint8List)) as Map;
    expect((file['items'] as List).single['command_id'], exportId(20));
    expect(first.choiceReads + second.choiceReads, 0);
  });

  testWidgets('A late file dialog result cannot affect the next account', (t) async {
    final first = ChoiceFake()..canExport = true;
    final second = ChoiceFake()..canExport = true;
    final active = StateProvider<SellerDirectoryRepository>((ref) => first);
    final container = await mountMovingPrivacy(t, active);
    await directoryClick(t, find.byKey(const Key('listing-export')));
    picker.pending = Completer<String?>();
    await t.tap(find.byKey(const Key('listing-export-save')));
    await t.pump();
    expect(picker.saved, hasLength(1));
    container.read(active.notifier).state = second;
    await t.pumpAndSettle();
    picker.pending!.completeError(StateError('late system error'));
    await t.pumpAndSettle();
    expect(find.byKey(const Key('listing-export-save')), findsNothing);
    expect(find.text('Filen kunde inte sparas. Försök igen.'), findsNothing);
    expect(find.text('Dina listval är klara att sparas.'), findsNothing);
    picker.pending = null;
    await directoryClick(t, find.byKey(const Key('listing-export')));
    await directoryClick(t, find.byKey(const Key('listing-export-save')));
    expect(picker.saved, hasLength(2));
    expect(second.exportCalls, [null]);
  });

  testWidgets('A new privacy refusal clears an already prepared export', (t) async {
    final repo = ChoiceFake()..canExport = true;
    final active = StateProvider<SellerDirectoryRepository>((ref) => repo);
    final container = await mountMovingPrivacy(t, active);
    await directoryClick(t, find.byKey(const Key('listing-export')));
    expect(find.byKey(const Key('listing-export-save')), findsOneWidget);
    repo.canExport = false;
    container.invalidate(sellerVisibilityPresentationProvider);
    await t.pumpAndSettle();
    expect(find.byKey(const Key('listing-export')), findsNothing);
    expect(find.byKey(const Key('listing-export-save')), findsNothing);
    expect(find.text('Dina listval är klara att sparas.'), findsNothing);
    expect(picker.saved, isEmpty);
  });

  testWidgets('Save retries reuse the completed export without changing its contents', (t) async {
    final repo = ChoiceFake()..canExport = true;
    picker.fail = true;
    await mountChoice(t, repo, const SellerVisibilityPage());
    await directoryClick(t, find.byKey(const Key('listing-export')));
    await directoryClick(t, find.byKey(const Key('listing-export-save')));
    expect(find.text('Filen kunde inte sparas. Försök igen.'), findsOneWidget);
    picker.fail = false;
    await directoryClick(t, find.byKey(const Key('listing-export-save')));
    expect(repo.exportCalls, [null]);
    expect(picker.saved, hasLength(2));
    expect(picker.saved[0]['bytes'], picker.saved[1]['bytes']);
  });

  testWidgets('An export action alone exposes privacy settings without reading membership', (t) async {
    final repo = ChoiceFake()..canChoose = false..canWithdraw = false..canExport = true;
    await mountChoice(t, repo, const SellerVisibilityEntry());
    expect(find.byKey(const Key('seller-visibility-entry')), findsOneWidget);
    await t.pumpWidget(const SizedBox());
    await mountChoice(t, repo, const SellerVisibilityPage());
    expect(find.byKey(const Key('listing-withdraw')), findsNothing);
    expect(find.byKey(const Key('listing-export')), findsOneWidget);
    expect(repo.choiceReads, 0);
    expect(repo.exportCalls, isEmpty);
  });

  test(
    'Choice and withdrawal send exact commands and withdrawal avoids membership reads',
    () async {
      final requests = <RequestOptions>[];
      final dio = Dio()
        ..interceptors.add(
          InterceptorsWrapper(
            onRequest: (r, h) {
              requests.add(r);
              final body = (r.data as Map?) ?? {};
              final data = r.path == ApiPaths.sellerDirectoryTexts
                  ? {
                      'actions': ['withdraw'],
                    }
                  : r.method == 'GET'
                  ? {
                      'choice': 'unset',
                      'revision': 'issued-by-server',
                      'notice_version': 'dpp.seller-listing.v1',
                      'notice_is_current': false,
                      'actions': ['choose_listing', 'withdraw'],
                    }
                  : r.method == 'PUT'
                  ? {
                      'command_id': body['command_id'],
                      'revision': 'new-revision',
                      'result': 'saved',
                    }
                  : {'command_id': body['command_id'], 'result': 'withdrawn'};
              h.resolve(
                Response(
                  requestOptions: r,
                  statusCode: 200,
                  data: directoryEnvelope(data),
                ),
              );
            },
          ),
        );
      final repo = SellerDirectoryRepository(dio);
      await repo.bootstrap();
      await repo.withdraw(commandId: 'withdrawal-1');
      expect(requests.map((r) => (r.method, r.path)), [
        ('GET', '/marketplace/texts'),
        ('POST', '/marketplace/me/listing-choice/withdrawals'),
      ]);
      expect(requests.last.data, {'command_id': 'withdrawal-1'});
      final choice = await repo.listingChoice();
      await repo.saveChoice(
        commandId: 'choice-1',
        revision: choice.revision,
        choice: 'yes',
        noticeVersion: choice.noticeVersion,
      );
      expect(requests.last.method, 'PUT');
      expect(requests.last.data, {
        'command_id': 'choice-1',
        'expected_revision': 'issued-by-server',
        'choice': 'yes',
        'notice_version': 'dpp.seller-listing.v1',
      });
    },
  );

  test(
    'Wrong receipt identity or an extra private revision invalidates withdrawal',
    () async {
      for (final extra in [
        {'command_id': 'another'},
        {'revision': 'private-revision'},
      ]) {
        final dio = Dio()
          ..interceptors.add(
            InterceptorsWrapper(
              onRequest: (r, h) {
                h.resolve(
                  Response(
                    requestOptions: r,
                    statusCode: 200,
                    data: directoryEnvelope({
                      'command_id': 'mine',
                      'result': 'withdrawn',
                      ...extra,
                    }),
                  ),
                );
              },
            ),
          );
        await expectLater(
          SellerDirectoryRepository(dio).withdraw(commandId: 'mine'),
          throwsFormatException,
        );
      }
      final dio = Dio()
        ..interceptors.add(
          InterceptorsWrapper(
            onRequest: (r, h) {
              h.resolve(
                Response(
                  requestOptions: r,
                  statusCode: 200,
                  data: directoryEnvelope({
                    'command_id': 'wrong',
                    'revision': 'next',
                    'result': 'saved',
                  }),
                ),
              );
            },
          ),
        );
      await expectLater(
        SellerDirectoryRepository(dio).saveChoice(
          commandId: 'mine',
          revision: 'shown',
          choice: 'yes',
          noticeVersion: 'current',
        ),
        throwsFormatException,
      );
    },
  );

  for (final oldChoice in ['unset', 'yes']) {
    testWidgets(
      'Previous choice $oldChoice needs confirmation after the current disclosure',
      (t) async {
        final repo = ChoiceFake()
          ..choice = oldChoice
          ..current = false;
        await mountChoice(
          t,
          repo,
          const SingleChildScrollView(child: SellerListingChoicePanel()),
        );
        expect(
          t
              .widget<FilledButton>(find.byKey(const Key('listing-save')))
              .onPressed,
          isNull,
        );
        expect(
          find.text(directoryTexts['marketplace.listing.current']!),
          findsNothing,
        );
        if (oldChoice == 'yes')
          expect(
            find.text(directoryTexts['marketplace.listing.obsolete']!),
            findsOneWidget,
          );
        await directoryClick(t, find.byKey(const Key('listing-choice-yes')));
        await directoryClick(t, find.byKey(const Key('listing-save')));
        expect(repo.saves.single['expected_revision'], 'server-revision');
        expect(repo.saves.single['notice_version'], 'dpp.seller-listing.v1');
        expect(repo.saves.single['choice'], 'yes');
        expect(find.text('Ditt val har sparats.'), findsOneWidget);
      },
    );
  }

  testWidgets(
    'Network failure preserves the choice and command while changed content gets a new identity',
    (t) async {
      final repo = ChoiceFake()..saveFailures = 3;
      await mountChoice(
        t,
        repo,
        const SingleChildScrollView(child: SellerListingChoicePanel()),
      );
      await directoryClick(t, find.byKey(const Key('listing-choice-yes')));
      await directoryClick(t, find.byKey(const Key('listing-save')));
      expect(
        find.text('Uppgifterna kunde inte hämtas. Försök igen.'),
        findsOneWidget,
      );
      await directoryClick(t, find.byKey(const Key('listing-save')));
      expect(repo.saves[0]['command_id'], repo.saves[1]['command_id']);
      await directoryClick(t, find.byKey(const Key('listing-choice-no')));
      await directoryClick(t, find.byKey(const Key('listing-save')));
      expect(repo.saves[2]['command_id'], isNot(repo.saves[0]['command_id']));
      expect(repo.saves[2]['choice'], 'no');
    },
  );

  testWidgets(
    'A late choice receipt cannot affect the next account',
    (t) async {
      final first = ChoiceFake()..savePending = Completer<void>();
      final second = ChoiceFake();
      final active = StateProvider<SellerDirectoryRepository>((ref) => first);
      final container = ProviderContainer(
        overrides: [
          sellerDirectoryRepositoryProvider.overrideWith(
            (ref) => ref.watch(active),
          ),
        ],
      );
      addTearDown(container.dispose);
      await t.pumpWidget(
        UncontrolledProviderScope(
          container: container,
          child: directoryApp(
            const SingleChildScrollView(child: SellerListingChoicePanel()),
          ),
        ),
      );
      await t.pumpAndSettle();
      await directoryClick(t, find.byKey(const Key('listing-choice-yes')));
      await t.tap(find.byKey(const Key('listing-save')));
      await t.pump();
      container.read(active.notifier).state = second;
      await t.pumpAndSettle();
      first.savePending!.complete();
      await t.pumpAndSettle();
      expect(find.text('Ditt val har sparats.'), findsNothing);
      expect(
        find.text('Du har inte valt att synas i säljarlistan.'),
        findsOneWidget,
      );
      expect(second.saves, isEmpty);
    },
  );

  testWidgets(
    'Privacy withdrawal avoids a membership GET and preserves the command on retry',
    (t) async {
      final repo = ChoiceFake()..withdrawFailures = 1;
      await mountChoice(t, repo, const SellerVisibilityPage());
      expect(repo.choiceReads, 0);
      for (var attempt = 0; attempt < 2; attempt++) {
        await directoryClick(t, find.byKey(const Key('listing-withdraw')));
        await directoryClick(
          t,
          find.byKey(const Key('listing-withdraw-confirm')),
        );
      }
      expect(repo.withdrawals, hasLength(2));
      expect(repo.withdrawals[0], repo.withdrawals[1]);
      expect(repo.choiceReads, 0);
      expect(repo.bootstrapReads, 1);
      expect(
        find.text('Din begäran att sluta synas i säljarlistan är sparad.'),
        findsOneWidget,
      );
      expect(find.byKey(const Key('listing-withdraw')), findsNothing);
    },
  );

  testWidgets(
    'An account switch dismisses withdrawal and sends nothing for the next account',
    (t) async {
      final first = ChoiceFake(), second = ChoiceFake();
      final active = StateProvider<SellerDirectoryRepository>((ref) => first);
      final container = ProviderContainer(
        overrides: [
          sellerDirectoryRepositoryProvider.overrideWith(
            (ref) => ref.watch(active),
          ),
          sellerVisibilityPresentationProvider.overrideWith(
            (ref) => ref.watch(sellerDirectoryRepositoryProvider).bootstrap(),
          ),
        ],
      );
      addTearDown(container.dispose);
      await t.pumpWidget(
        UncontrolledProviderScope(
          container: container,
          child: directoryApp(const SellerVisibilityPage()),
        ),
      );
      await t.pumpAndSettle();
      await directoryClick(t, find.byKey(const Key('listing-withdraw')));
      expect(find.byType(AlertDialog), findsOneWidget);
      container.read(active.notifier).state = second;
      await t.pumpAndSettle();
      expect(find.byType(AlertDialog), findsNothing);
      expect(first.withdrawals, isEmpty);
      expect(second.withdrawals, isEmpty);
    },
  );

  testWidgets(
    'Disabled privacy bootstrap hides entry and actions without a personal lookup',
    (t) async {
      final repo = ChoiceFake()..canWithdraw = false;
      await mountChoice(t, repo, const SellerVisibilityEntry());
      expect(find.byKey(const Key('seller-visibility-entry')), findsNothing);
      expect(repo.choiceReads, 0);
      await t.pumpWidget(const SizedBox());
      await mountChoice(t, repo, const SellerVisibilityPage());
      expect(find.byKey(const Key('listing-withdraw')), findsNothing);
      expect(repo.choiceReads, 0);
      expect(repo.withdrawals, isEmpty);
    },
  );

  testWidgets(
    'Settings opens the separate privacy view without reading list choices',
    (t) async {
      final repo = ChoiceFake();
      final router = GoRouter(
        routes: [
          GoRoute(
            path: '/',
            builder: (_, __) => const Scaffold(body: SellerVisibilityEntry()),
          ),
          GoRoute(
            path: RoutePath.sellerVisibility,
            name: AppRoute.sellerVisibility,
            builder: (_, __) => const SellerVisibilityPage(),
          ),
        ],
      );
      addTearDown(router.dispose);
      await t.pumpWidget(
        ProviderScope(
          overrides: [
            sellerDirectoryRepositoryProvider.overrideWithValue(repo),
            sellerVisibilityPresentationProvider.overrideWith(
              (ref) => ref.watch(sellerDirectoryRepositoryProvider).bootstrap(),
            ),
          ],
          child: MaterialApp.router(routerConfig: router),
        ),
      );
      await t.pumpAndSettle();
      await directoryClick(t, find.byKey(const Key('seller-visibility-entry')));
      expect(
        GoRouterState.of(t.element(find.byType(SellerVisibilityPage))).uri.path,
        RoutePath.sellerVisibility,
      );
      expect(find.byKey(const Key('listing-withdraw')), findsOneWidget);
      expect(repo.choiceReads, 0);
    },
  );
}
