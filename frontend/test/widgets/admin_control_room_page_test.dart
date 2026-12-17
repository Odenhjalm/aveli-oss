import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:mocktail/mocktail.dart';

import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/features/admin/data/canonical_admin_view.dart';
import 'package:aveli/features/community/application/community_providers.dart';
import 'package:aveli/features/community/data/admin_repository.dart';
import 'package:aveli/features/community/presentation/admin_page.dart';
import '../helpers/admin_test_fixtures.dart';
import '../helpers/app_shell_test_overrides.dart';
import '../helpers/test_asset_bundle.dart';

class _MockAdminRepository extends Mock implements AdminRepository {}

void main() {
  late _MockAdminRepository adminRepository;

  setUpAll(installTestAssetBundle);

  setUp(() {
    adminRepository = _MockAdminRepository();
  });

  testWidgets('/admin?flow_id=x renders CanonicalAdminView only', (
    tester,
  ) async {
    when(
      () => adminRepository.fetchCanonicalObservatory('flow-test'),
    ).thenAnswer(
      (_) async => CanonicalAdminView.fromJson(
        sampleCanonicalAdminViewPayload(flowId: 'flow-test'),
      ),
    );

    await _pumpAdminPage(
      tester,
      adminRepository: adminRepository,
      initialLocation: '${RoutePath.admin}?flow_id=flow-test',
      size: const Size(1440, 1080),
    );

    expect(
      find.byKey(const ValueKey<String>('admin-nav-control-room')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('admin-canonical-header')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('admin-canonical-authority')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('admin-canonical-policy-detail')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('admin-canonical-replay-detail')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('admin-canonical-explanation-detail')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('admin-canonical-domain-surface')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('admin-canonical-projection-registry')),
      findsOneWidget,
    );
    expect(
      find.textContaining('canonical_admin_view_v1', findRichText: true),
      findsOneWidget,
    );
    expect(
      find.textContaining(
        'observability_projection_not_domain_truth',
        findRichText: true,
      ),
      findsOneWidget,
    );
    expect(
      find.textContaining(
        'requires an explicit CounterfactualScenario',
        findRichText: true,
      ),
      findsWidgets,
    );
    expect(
      find.textContaining('settlement-1', findRichText: true),
      findsWidgets,
    );
    expect(
      find.textContaining('missing_router_decision_chain', findRichText: true),
      findsWidgets,
    );
    expect(
      find.textContaining(
        'Resolve policy violations before App Review submission.',
        findRichText: true,
      ),
      findsOneWidget,
    );
    expect(
      find.textContaining('RECEIVED > VALIDATION_RESULT', findRichText: true),
      findsOneWidget,
    );
    expect(
      find.textContaining(
        'flow replay does not expose media_id or lesson_id',
        findRichText: true,
      ),
      findsWidgets,
    );
    expect(
      find.textContaining(
        'MCP media_control_plane.validate_runtime_projection',
        findRichText: true,
      ),
      findsWidgets,
    );

    verify(
      () => adminRepository.fetchCanonicalObservatory('flow-test'),
    ).called(1);
    verifyNever(() => adminRepository.fetchSettings());
  });

  testWidgets('/admin without flow_id shows explicit missing-flow state', (
    tester,
  ) async {
    await _pumpAdminPage(
      tester,
      adminRepository: adminRepository,
      initialLocation: RoutePath.admin,
      size: const Size(720, 1280),
    );

    expect(
      find.text(
        'No flow_id selected. Add ?flow_id=... to inspect a canonical flow.',
      ),
      findsOneWidget,
    );
    expect(
      find.textContaining('local_startup_trace_id', findRichText: true),
      findsOneWidget,
    );

    verifyNever(() => adminRepository.fetchCanonicalObservatory(any()));
    verifyNever(() => adminRepository.fetchSettings());
  });
}

Future<void> _pumpAdminPage(
  WidgetTester tester, {
  required AdminRepository adminRepository,
  required String initialLocation,
  required Size size,
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1.0;
  addTearDown(() {
    tester.view.resetPhysicalSize();
    tester.view.resetDevicePixelRatio();
  });

  final router = GoRouter(
    initialLocation: initialLocation,
    routes: [
      GoRoute(
        path: RoutePath.admin,
        builder: (context, state) => const AdminPage(),
      ),
    ],
  );
  addTearDown(router.dispose);

  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        ...adminShellTestOverrides(),
        adminRepositoryProvider.overrideWithValue(adminRepository),
      ],
      child: MaterialApp.router(routerConfig: router),
    ),
  );

  await tester.pump();
  await tester.pump(const Duration(milliseconds: 50));
}
