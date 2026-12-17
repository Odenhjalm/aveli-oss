import 'dart:async';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/practice/materials/practice_material_models.dart';
import 'package:aveli/features/practice/materials/practice_material_panel.dart';
import 'package:aveli/features/practice/materials/practice_material_repository.dart';
import 'package:aveli/shared/download/authenticated_download_service.dart';
import 'package:aveli/shared/download/authenticated_download_failure.dart';
import 'practice_material_models_test.dart' show materialFixture;
import 'practice_material_repository_test.dart' show materialRepository;

class MaterialDownloads implements AuthenticatedDownloadService {
  final started = <String>[], saved = <String>[];
  Completer<void>? response;
  AuthenticatedDownloadFailure? failure;
  @override
  Future<void> startDownload(
    String endpoint, {
    String? suggestedName,
    bool Function()? isCurrent,
  }) async {
    started.add(endpoint);
    if (failure != null) throw failure!;
    if (response != null) await response!.future;
    if (isCurrent?.call() ?? true) saved.add(endpoint);
  }
}

Future<ProviderContainer> mountMaterial(
  WidgetTester tester,
  PracticeMaterialDefinition d,
  PracticeMaterialRepository repo,
  MaterialDownloads downloads,
) async {
  final container = ProviderContainer(
    overrides: [
      authSessionScopeProvider.overrideWithValue(
        const AuthSessionScope.authenticated(
          userId: 'synthetic-material-owner',
          generation: 1,
        ),
      ),
      authenticatedDownloadServiceProvider.overrideWithValue(downloads),
    ],
  );
  addTearDown(container.dispose);
  await tester.pumpWidget(
    UncontrolledProviderScope(
      container: container,
      child: MaterialApp(
        home: Scaffold(
          body: SingleChildScrollView(
            child: PracticeMaterialPanel(definition: d, repository: repo),
          ),
        ),
      ),
    ),
  );
  await tester.pumpAndSettle();
  return container;
}

void main() {
  testWidgets(
    'covering route invalidates a late file save and return rereads material',
    (tester) async {
      final f = materialFixture();
      final (repo, _) = materialRepository(f);
      final d = PracticeMaterialDefinition.fromRequirements(f['preview']);
      final downloads = MaterialDownloads()..response = Completer<void>();
      await mountMaterial(tester, d, repo, downloads);
      final button = find.byKey(ValueKey('practice-pdf-${d.pdfRefs[0]}'));
      await tester.ensureVisible(button);
      await tester.tap(button);
      await tester.pumpAndSettle();
      final nav = Navigator.of(
        tester.element(find.byType(PracticeMaterialPanel)),
      );
      unawaited(
        nav.push(
          MaterialPageRoute<void>(
            builder: (_) => const Scaffold(body: Text('Other route')),
          ),
        ),
      );
      await tester.pumpAndSettle();
      downloads.response!.complete();
      await tester.pumpAndSettle();
      expect(downloads.saved, isEmpty);
      nav.pop();
      await tester.pumpAndSettle();
      expect(find.text(d.method), findsOneWidget);
      expect(
        tester
            .widget<TextButton>(
              find.byKey(ValueKey('practice-pdf-${d.pdfRefs[0]}')),
            )
            .onPressed,
        isNotNull,
      );
    },
  );
  testWidgets(
    'new exact pin reads its PDFs without borrowing current preview',
    (tester) async {
      final f = materialFixture();
      final (repo, adapter) = materialRepository(f);
      final d = PracticeMaterialDefinition.fromRequirements(f['pinned']);
      await mountMaterial(tester, d, repo, MaterialDownloads());
      expect(find.text(d.method), findsOneWidget);
      expect(
        find.byKey(ValueKey('practice-pdf-${d.pdfRefs[0]}')),
        findsOneWidget,
      );
      expect(
        adapter.requests
            .where((r) => r.path.contains('/practice-materials/'))
            .every(
              (r) =>
                  r.queryParameters['requirements_version_ref'] == d.versionRef,
            ),
        true,
      );
    },
  );
  testWidgets(
    'new session hides the old method until fresh protected material arrives',
    (tester) async {
      final f = materialFixture();
      final (repo, adapter) = materialRepository(f);
      final d = PracticeMaterialDefinition.fromRequirements(f['preview']);
      final downloads = MaterialDownloads(),
          pending = Completer<ResponseBody>();
      final container = await mountMaterial(tester, d, repo, downloads);
      expect(find.text(d.method), findsOneWidget);
      adapter.respond = (o) => pending.future;
      container.updateOverrides([
        authSessionScopeProvider.overrideWithValue(
          const AuthSessionScope.authenticated(
            userId: 'different-material-owner',
            generation: 2,
          ),
        ),
        authenticatedDownloadServiceProvider.overrideWithValue(downloads),
      ]);
      await tester.pump();
      expect(find.text(d.method), findsNothing);
      expect(
        find.byKey(ValueKey('practice-pdf-${d.pdfRefs[0]}')),
        findsNothing,
      );
      await tester.pumpWidget(const SizedBox());
      pending.complete(adapter.json(f['bootstrap']));
      await tester.pumpAndSettle();
    },
  );
  testWidgets('completed byte GET denial clears all protected material', (
    tester,
  ) async {
    final f = materialFixture();
    final (repo, _) = materialRepository(f);
    final d = PracticeMaterialDefinition.fromRequirements(f['preview']);
    final downloads = MaterialDownloads()
      ..failure = const AuthenticatedDownloadFailure(403);
    await mountMaterial(tester, d, repo, downloads);
    final button = find.byKey(ValueKey('practice-pdf-${d.pdfRefs[0]}'));
    await tester.ensureVisible(button);
    await tester.tap(button);
    await tester.pumpAndSettle();
    expect(downloads.started.length, 1);
    expect(downloads.saved, isEmpty);
    expect(find.text(d.method), findsNothing);
    expect(find.byKey(ValueKey('practice-pdf-${d.pdfRefs[1]}')), findsNothing);
  });
  testWidgets(
    'real preview renders method, five permitted headings and PDF buttons without form inputs',
    (tester) async {
      final f = materialFixture();
      final (repo, adapter) = materialRepository(f);
      final d = PracticeMaterialDefinition.fromRequirements(f['preview']);
      final downloads = MaterialDownloads();
      await mountMaterial(tester, d, repo, downloads);
      expect(find.text(d.method), findsOneWidget);
      expect(find.byType(TextField), findsNothing);
      for (final field in f['preview_template']['template']['fields']) {
        expect(find.text(field['label']), findsOneWidget);
      }
      final button = find.byKey(ValueKey('practice-pdf-${d.pdfRefs[0]}'));
      await tester.ensureVisible(button);
      await tester.tap(button);
      await tester.pumpAndSettle();
      expect(downloads.saved.length, 1);
      expect(
        adapter.requests.where((r) => r.path == d.path(d.pdfRefs[0])).length,
        2,
      );
    },
  );
  testWidgets(
    'pause while reauthorization is pending suppresses the late download',
    (tester) async {
      final f = materialFixture();
      final (repo, adapter) = materialRepository(f);
      final d = PracticeMaterialDefinition.fromRequirements(f['preview']);
      final downloads = MaterialDownloads(), late = Completer<ResponseBody>();
      await mountMaterial(tester, d, repo, downloads);
      adapter.respond = (o) => late.future;
      final button = find.byKey(ValueKey('practice-pdf-${d.pdfRefs[0]}'));
      await tester.ensureVisible(button);
      await tester.tap(button);
      await tester.pump();
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
      await tester.pump();
      expect(find.text(d.method), findsNothing);
      late.complete(adapter.json(f['preview_pdfs'][0]));
      await tester.pumpAndSettle();
      expect(downloads.started, isEmpty);
      await tester.pumpWidget(const SizedBox());
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await tester.pumpAndSettle();
    },
  );
  testWidgets(
    'unmount during byte transfer invalidates final save authorization',
    (tester) async {
      final f = materialFixture();
      final (repo, _) = materialRepository(f);
      final d = PracticeMaterialDefinition.fromRequirements(f['preview']);
      final downloads = MaterialDownloads()..response = Completer<void>();
      await mountMaterial(tester, d, repo, downloads);
      final button = find.byKey(ValueKey('practice-pdf-${d.pdfRefs[0]}'));
      await tester.ensureVisible(button);
      await tester.tap(button);
      await tester.pumpAndSettle();
      expect(downloads.started.length, 1);
      await tester.pumpWidget(const SizedBox());
      downloads.response!.complete();
      await tester.pumpAndSettle();
      expect(downloads.saved, isEmpty);
    },
  );
  testWidgets(
    'fresh denial clears the method, template and all file controls',
    (tester) async {
      final f = materialFixture();
      final (repo, adapter) = materialRepository(f);
      final d = PracticeMaterialDefinition.fromRequirements(f['preview']);
      final downloads = MaterialDownloads();
      await mountMaterial(tester, d, repo, downloads);
      adapter.respond = (o) async => adapter.json({
        'detail': {
          'code': 'material_access_denied',
          'facts': {},
          'message': 'Du har inte tillgång till det här materialet.',
        },
      }, 403);
      final button = find.byKey(ValueKey('practice-pdf-${d.pdfRefs[0]}'));
      await tester.ensureVisible(button);
      await tester.tap(button);
      await tester.pumpAndSettle();
      expect(find.text(d.method), findsNothing);
      expect(
        find.byKey(ValueKey('practice-pdf-${d.pdfRefs[1]}')),
        findsNothing,
      );
      expect(downloads.started, isEmpty);
    },
  );
}
