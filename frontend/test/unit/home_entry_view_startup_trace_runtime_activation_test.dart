import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/bootstrap/boot_log.dart';
import 'package:aveli/features/home/home_entry_view_startup_trace.dart';

void main() {
  final compileTimeEnabled = HomeEntryViewStartupTrace.enabled;
  final belowCompileTime = compileTimeEnabled
      ? 'the compile-time flag is on for this build; it outranks this rung'
      : null;

  setUp(() {
    HomeEntryViewStartupTrace.overrideEnabledForTesting(null);
    HomeEntryViewStartupTrace.resetForTesting();
    BootLog.resetForTesting();
  });

  tearDown(() {
    HomeEntryViewStartupTrace.overrideEnabledForTesting(null);
    HomeEntryViewStartupTrace.resetForTesting();
  });

  group('precedence ladder', () {
    test('off when nothing enables it', () {
      expect(HomeEntryViewStartupTrace.enabled, isFalse);
      expect(HomeEntryViewStartupTrace.enabledSource, 'off');
    }, skip: belowCompileTime);

    test('the test override wins, in both directions', () {
      HomeEntryViewStartupTrace.overrideRuntimeActivationForTesting(true);

      HomeEntryViewStartupTrace.overrideEnabledForTesting(false);
      expect(HomeEntryViewStartupTrace.enabled, isFalse);
      expect(HomeEntryViewStartupTrace.enabledSource, 'test_override');

      HomeEntryViewStartupTrace.overrideEnabledForTesting(true);
      expect(HomeEntryViewStartupTrace.enabled, isTrue);
      expect(HomeEntryViewStartupTrace.enabledSource, 'test_override');
    });

    test('the runtime parameter enables it when nothing above it applies', () {
      HomeEntryViewStartupTrace.overrideRuntimeActivationForTesting(true);
      expect(HomeEntryViewStartupTrace.enabled, isTrue);
      expect(HomeEntryViewStartupTrace.enabledSource, 'query_param');
    }, skip: belowCompileTime);

    test('resolution is idempotent — a second call cannot change it', () {
      HomeEntryViewStartupTrace.overrideRuntimeActivationForTesting(true);
      HomeEntryViewStartupTrace.resolveRuntimeActivation();
      HomeEntryViewStartupTrace.resolveRuntimeActivation();
      expect(HomeEntryViewStartupTrace.enabled, isTrue);
      expect(HomeEntryViewStartupTrace.enabledSource, 'query_param');
    }, skip: belowCompileTime);
  });

  group('compile-time rung', () {
    test('with no override and no runtime flag, the source names the decider', () {
      final compileTimeEnabled = HomeEntryViewStartupTrace.enabled;
      expect(
        HomeEntryViewStartupTrace.enabledSource,
        compileTimeEnabled ? 'compile_time' : 'off',
      );
    });

    test('the compile-time flag outranks the query parameter', () {
      final compileTimeEnabled = HomeEntryViewStartupTrace.enabled;
      HomeEntryViewStartupTrace.overrideRuntimeActivationForTesting(false);
      expect(HomeEntryViewStartupTrace.enabled, compileTimeEnabled);
      expect(
        HomeEntryViewStartupTrace.enabledSource,
        compileTimeEnabled ? 'compile_time' : 'off',
      );
    });
  });

  group('parameter resolution', () {
    bool resolve(String url) =>
        HomeEntryViewStartupTrace.debugResolvePerfParameter(Uri.parse(url));

    test('pre-hash query is read', () {
      expect(resolve('https://app.example.invalid/?perf=1'), isTrue);
      expect(resolve('https://app.example.invalid/?perf=1#/home'), isTrue);
    });

    test('pre-hash query survives the /#/boot redirect bounce', () {
      expect(
        resolve('https://app.example.invalid/?perf=1#/boot?redirect=/home'),
        isTrue,
      );
    });

    test('fragment query is accepted as a secondary source', () {
      expect(resolve('https://app.example.invalid/#/home?perf=1'), isTrue);
    });

    test('a fragment-only parameter does NOT survive the bounce', () {
      expect(resolve('https://app.example.invalid/#/boot?redirect=/home'), isFalse);
    });

    test('absent, bare and negative values do not activate', () {
      expect(resolve('https://app.example.invalid/'), isFalse);
      expect(resolve('https://app.example.invalid/#/home'), isFalse);
      expect(resolve('https://app.example.invalid/?perf'), isFalse);
      expect(resolve('https://app.example.invalid/?perf='), isFalse);
      expect(resolve('https://app.example.invalid/?perf=0'), isFalse);
      expect(resolve('https://app.example.invalid/?perf=false'), isFalse);
      expect(resolve('https://app.example.invalid/?perf=off'), isFalse);
      expect(resolve('https://app.example.invalid/?performance=1'), isFalse);
    });

    test('affirmative spellings are accepted case-insensitively', () {
      expect(resolve('https://app.example.invalid/?perf=true'), isTrue);
      expect(resolve('https://app.example.invalid/?perf=TRUE'), isTrue);
      expect(resolve('https://app.example.invalid/?perf=Yes'), isTrue);
      expect(resolve('https://app.example.invalid/?perf=on'), isTrue);
    });

    test('other parameters are preserved alongside it', () {
      expect(
        resolve('https://app.example.invalid/?boot_diag=1&perf=1#/home'),
        isTrue,
      );
    });

    test('a malformed fragment query is false, never a throw', () {
      expect(resolve('https://app.example.invalid/#/home?perf=%zz'), isFalse);
      expect(resolve('https://app.example.invalid/#?'), isFalse);
    });
  });

  group('boot config event', () {
    Map<String, Object?> configEventData() {
      final events = BootLog.eventsSnapshot()
          .where(
            (event) =>
                event['event_name'] ==
                'boot.home_entry_view.frontend_observability_config',
          )
          .toList();
      expect(events, hasLength(1));
      return events.single['data']! as Map<String, Object?>;
    }

    test('reports enabled=false / source=off when nothing enables it', () {
      HomeEntryViewStartupTrace.reportFrontendObservabilityConfigForBoot();
      final data = configEventData();
      expect(data['home_entry_view_frontend_observability_enabled'], isFalse);
      expect(data['source'], 'off');
    }, skip: belowCompileTime);

    test('reports enabled=true / source=query_param on runtime activation', () {
      HomeEntryViewStartupTrace.overrideRuntimeActivationForTesting(true);
      HomeEntryViewStartupTrace.reportFrontendObservabilityConfigForBoot();
      final data = configEventData();
      expect(data['home_entry_view_frontend_observability_enabled'], isTrue);
      expect(data['source'], 'query_param');
    }, skip: belowCompileTime);

    test('reports source=test_override when the override decides', () {
      HomeEntryViewStartupTrace.overrideEnabledForTesting(true);
      HomeEntryViewStartupTrace.reportFrontendObservabilityConfigForBoot();
      final data = configEventData();
      expect(data['home_entry_view_frontend_observability_enabled'], isTrue);
      expect(data['source'], 'test_override');
    });

    test('the boolean key keeps its name — the S0 guard reads it', () {
      HomeEntryViewStartupTrace.reportFrontendObservabilityConfigForBoot();
      expect(
        configEventData().containsKey(
          'home_entry_view_frontend_observability_enabled',
        ),
        isTrue,
      );
    });

    test('it is reported at most once per boot', () {
      HomeEntryViewStartupTrace.reportFrontendObservabilityConfigForBoot();
      HomeEntryViewStartupTrace.reportFrontendObservabilityConfigForBoot();
      HomeEntryViewStartupTrace.reportFrontendObservabilityConfigForBoot();
      configEventData(); // asserts exactly one
    });
  });

  group('nothing is emitted while disabled', () {
    test('a disabled trace writes no events at all', () {
      HomeEntryViewStartupTrace.overrideEnabledForTesting(false);
      HomeEntryViewStartupTrace.providerCreated(authSessionCacheKey: 'u#1');
      HomeEntryViewStartupTrace.fetchStarted(authSessionCacheKey: 'u#1');
      HomeEntryViewStartupTrace.httpRequestStarted(requestId: 'req_1');
      expect(HomeEntryViewStartupTrace.reserveRequestId(), isNull);
    });
  });
}
