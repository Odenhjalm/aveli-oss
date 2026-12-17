# Flutter client and Next.js landing site

The Flutter package uses its own backend and client configuration. The landing site lives in `landing/` and has a separate dependency lock. Use a disposable local environment and synthetic users. Never put service keys or production identifiers in client builds.

## Inspect the client

With a Flutter SDK compatible with `pubspec.yaml`, use the commands below from this directory to explore the client. Dependency installation may need network access. The full analyzer and Flutter test suite remain unverified for this preview.

```sh
flutter pub get
flutter analyze
flutter test
```

Read `lib/core/env/env_resolver.dart` for compile-time settings. Supply your own non-production API URL, redirects and public identifiers. If no Firebase application is selected, the optional Firebase bootstrap is skipped. Do not copy production configurations into source control.

The landing checkout pages show an app link only when you configure `NEXT_PUBLIC_APP_URL` at build time. The native invitation examples use `app.example.invalid`. Configure an HTTPS host you control in both the client and platform associations before testing invitation links with a real device.

## Inspect web flags

From this directory, the following command prints the four Flutter arguments without building or contacting a service. The utility accepts only `true` and `false`. Subscriptions and home entry diagnostics default to disabled.

```sh
FLUTTER_AVELI_PURCHASES_ENABLED=false \
FLUTTER_AVELI_LIVE_CLASSROOM_RUNTIME_ENABLED=false \
bash tool/web_flags.sh
```

Tests use the [sample web configuration](test/fixtures/web_contract/) to check routing, cache rules and explicit feature selection. These fixtures model local checks. They do not configure a hosting provider.

## Distribution boundaries

The example uses a neutral launch tile, platform typography and text labels for payment methods. The sample notices are not legal terms. Identity, signing, production builds, DNS, store listings and deployment belong to each operator.

The local background effects source is included without external media, inference runtimes, third-party bundles or weights. Those optional adapters require independently reviewed dependencies. The default client does not bundle a boot video. This source snapshot carries no platform acceptance or integration certification.
