import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';

final _pendingLogo = Completer<BrandLogoRenderInput>().future;
final _pendingBackground = Completer<UiBackgroundRenderInput>().future;

List<Override> appShellRenderInputOverrides() {
  return [
    brandLogoRenderInputProvider.overrideWith((ref) => _pendingLogo),
    uiBackgroundRenderInputProvider.overrideWith(
      (ref, key) => _pendingBackground,
    ),
  ];
}

List<Override> adminShellTestOverrides() => [
  ...appShellRenderInputOverrides(),
  authSessionScopeProvider.overrideWithValue(
    const AuthSessionScope.anonymous(),
  ),
];
