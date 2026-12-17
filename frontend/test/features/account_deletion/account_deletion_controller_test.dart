import 'package:flutter_test/flutter_test.dart';
import 'package:mocktail/mocktail.dart';

import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/features/account_deletion/application/account_deletion_controller.dart';
import 'package:aveli/features/account_deletion/data/account_deletion_repository.dart';

class _MockAccountDeletionRepository extends Mock
    implements AccountDeletionRepository {}

void main() {
  group('AccountDeletionController', () {
    late _MockAccountDeletionRepository repository;
    late AccountDeletionController controller;

    setUp(() {
      repository = _MockAccountDeletionRepository();
      controller = AccountDeletionController(repository);
    });

    tearDown(() {
      controller.dispose();
    });

    test('preflight eligibility is driven by backend canExecute', () async {
      when(() => repository.preflight()).thenAnswer(
        (_) async => _preflight(
          status: AccountDeletionPreflightStatus.eligible,
          canExecute: true,
        ),
      );

      await controller.loadPreflight();

      expect(controller.state.phase, AccountDeletionViewPhase.eligible);
      expect(controller.state.preflight?.preflightDigest, _digest);
      verify(() => repository.preflight()).called(1);
    });

    test(
      'relinquish-required executable preflight stays in confirmation flow',
      () async {
        when(() => repository.preflight()).thenAnswer(
          (_) async => _preflight(
            status: AccountDeletionPreflightStatus.blocked,
            canExecute: true,
            requiresPremiumAccessRelinquishAcknowledgement: true,
          ),
        );

        await controller.loadPreflight();

        expect(controller.state.phase, AccountDeletionViewPhase.eligible);
        expect(
          controller
              .state
              .preflight
              ?.requiresPremiumAccessRelinquishAcknowledgement,
          isTrue,
        );
        verify(() => repository.preflight()).called(1);
      },
    );

    test(
      'completed replay is canonical truth, not a second execution',
      () async {
        when(
          () => repository.execute(
            preflightDigest: _digest,
            premiumAccessRelinquishAcknowledged: true,
          ),
        ).thenAnswer(
          (_) async => const AccountDeletionExecuteResult(
            status: AccountDeletionResultStatus.completed,
            requestId: 'request-1',
            targetUserId: 'user-1',
            clearAuth: true,
            route: 'landing',
            replay: true,
          ),
        );
        controller.state = AccountDeletionViewState(
          phase: AccountDeletionViewPhase.eligible,
          preflight: _preflight(
            status: AccountDeletionPreflightStatus.eligible,
            canExecute: true,
          ),
        );

        final result = await controller.executeConfirmed(
          premiumAccessRelinquishAcknowledged: true,
        );

        expect(result?.replay, isTrue);
        expect(controller.state.phase, AccountDeletionViewPhase.completed);
        verify(
          () => repository.execute(
            preflightDigest: _digest,
            premiumAccessRelinquishAcknowledged: true,
          ),
        ).called(1);
      },
    );

    test(
      'execute requires premium relinquish acknowledgement only when backend asks',
      () async {
        controller.state = AccountDeletionViewState(
          phase: AccountDeletionViewPhase.eligible,
          preflight: _preflight(
            status: AccountDeletionPreflightStatus.eligible,
            canExecute: true,
            requiresPremiumAccessRelinquishAcknowledgement: true,
          ),
        );

        final result = await controller.executeConfirmed(
          premiumAccessRelinquishAcknowledged: false,
        );

        expect(result, isNull);
        expect(controller.state.phase, AccountDeletionViewPhase.error);
        expect(controller.state.message, contains('premiumåtkomsten avslutas'));
        verifyNever(
          () => repository.execute(
            preflightDigest: _digest,
            premiumAccessRelinquishAcknowledged: false,
          ),
        );
        verifyNever(
          () => repository.execute(
            preflightDigest: _digest,
            premiumAccessRelinquishAcknowledged: true,
          ),
        );
      },
    );

    test(
      'execute can continue without premium relinquish acknowledgement when backend does not require it',
      () async {
        when(
          () => repository.execute(
            preflightDigest: _digest,
            premiumAccessRelinquishAcknowledged: false,
          ),
        ).thenAnswer(
          (_) async => const AccountDeletionExecuteResult(
            status: AccountDeletionResultStatus.completed,
            requestId: 'request-1',
            targetUserId: 'user-1',
            clearAuth: true,
            route: 'landing',
            replay: false,
          ),
        );
        controller.state = AccountDeletionViewState(
          phase: AccountDeletionViewPhase.eligible,
          preflight: _preflight(
            status: AccountDeletionPreflightStatus.eligible,
            canExecute: true,
          ),
        );

        final result = await controller.executeConfirmed(
          premiumAccessRelinquishAcknowledged: false,
        );

        expect(result?.isCompleted, isTrue);
        verify(
          () => repository.execute(
            preflightDigest: _digest,
            premiumAccessRelinquishAcknowledged: false,
          ),
        ).called(1);
      },
    );

    test(
      'unauthorized preflight becomes neutral session expired state',
      () async {
        when(() => repository.preflight()).thenThrow(
          UnauthorizedFailure(message: 'Behörighet saknas. Logga in igen.'),
        );

        await controller.loadPreflight();

        expect(controller.state.phase, AccountDeletionViewPhase.sessionExpired);
        expect(controller.state.result, isNull);
        expect(controller.state.message, contains('Sessionen har gått ut'));
      },
    );
  });
}

const _digest =
    'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa';

AccountDeletionPreflight _preflight({
  required AccountDeletionPreflightStatus status,
  required bool canExecute,
  bool requiresPremiumAccessRelinquishAcknowledgement = false,
}) {
  return AccountDeletionPreflight(
    status: status,
    canExecute: canExecute,
    preflightDigest: _digest,
    generatedAt: DateTime.utc(2026, 5, 19, 8),
    subjectState: 'active',
    blockers: const [],
    hardBlockers: const [],
    temporaryBlockers: const [],
    archivalNotices: const [],
    informationalNotices: const [],
    requiresPremiumAccessRelinquishAcknowledgement:
        requiresPremiumAccessRelinquishAcknowledgement,
    executionEnabled: canExecute,
    executionBlockers: const [],
  );
}
