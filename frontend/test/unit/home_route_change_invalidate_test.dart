import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  late ProviderContainer container;
  late int builds;

  setUp(() {
    builds = 0;
  });

  tearDown(() => container.dispose());

  late AutoDisposeFutureProvider<int> provider;

  void makeProvider({required Duration delay}) {
    provider = FutureProvider.autoDispose<int>((ref) async {
      final n = ++builds;
      await Future<void>.delayed(delay);
      return n;
    });
    container = ProviderContainer();
    container.listen(provider, (_, _) {}, fireImmediately: true);
  }

  bool shouldInvalidate(AsyncValue<int> current) =>
      current.hasValue || current.hasError;

  group('the route-change invalidate predicate', () {
    test(
      'a never-resolved provider is NOT invalidated — the cold-load case',
      () async {
        makeProvider(delay: const Duration(milliseconds: 50));

        final current = container.read(provider);
        expect(current.hasValue, isFalse, reason: 'fetch #1 has not completed');
        expect(shouldInvalidate(current), isFalse);

        await container.read(provider.future);
        expect(builds, 1);
      },
    );

    test(
      'a resolved provider IS invalidated — a real refresh still works',
      () async {
        makeProvider(delay: Duration.zero);
        await container.read(provider.future);
        expect(builds, 1);

        final current = container.read(provider);
        expect(current.hasValue, isTrue);
        expect(shouldInvalidate(current), isTrue);

        container.invalidate(provider);
        await container.read(provider.future);
        expect(
          builds,
          2,
          reason: 'a route change after data has landed refetches',
        );
      },
    );

    test('an ERRORED provider IS invalidated — a failed first fetch must not '
        'strand the user', () async {
      var attempts = 0;
      provider = FutureProvider.autoDispose<int>((ref) async {
        attempts += 1;
        if (attempts == 1) throw StateError('entry-view failed');
        return attempts;
      });
      container = ProviderContainer();
      container.listen(provider, (_, _) {}, fireImmediately: true);
      await expectLater(
        container.read(provider.future),
        throwsA(isA<StateError>()),
      );

      final current = container.read(provider);
      expect(current.hasError, isTrue);
      expect(current.hasValue, isFalse, reason: 'AsyncError carries no value');
      expect(
        shouldInvalidate(current),
        isTrue,
        reason: 'terminal means data OR error',
      );

      container.invalidate(provider);
      expect(await container.read(provider.future), 2);
      expect(attempts, 2);
    });

    test('the resume path uses the SAME terminal predicate — web fires resumed '
        'on every window focus', () async {
      makeProvider(delay: const Duration(milliseconds: 50));
      expect(
        shouldInvalidate(container.read(provider)),
        isFalse,
        reason: 'focus during boot: leave the in-flight fetch alone',
      );
      await container.read(provider.future);
      expect(
        shouldInvalidate(container.read(provider)),
        isTrue,
        reason: 'focus after data: a resume refresh is a legitimate refresh',
      );
      expect(builds, 1);
    });

    test(
      'the OLD behaviour orphans the in-flight fetch — the defect, pinned',
      () async {
        makeProvider(delay: const Duration(milliseconds: 50));
        expect(container.read(provider).hasValue, isFalse);

        container.invalidate(provider);
        await container.read(provider.future);

        expect(builds, 2);
      },
    );
  });
}
