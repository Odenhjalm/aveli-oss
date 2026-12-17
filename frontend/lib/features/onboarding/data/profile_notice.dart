import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/errors/app_failure.dart';

class ProfileNotice {
  const ProfileNotice({
    required this.textVersion,
    required this.title,
    required this.body,
  });

  final String textVersion;
  final String title;
  final String body;

  factory ProfileNotice.fromJson(Map<String, dynamic> json) {
    String requiredText(String key) {
      final value = json[key];
      if (value is! String || value.trim().isEmpty) {
        throw FormatException('Missing profile information field: $key');
      }
      return value;
    }

    return ProfileNotice(
      textVersion: requiredText('notice_text_version'),
      title: requiredText('title'),
      body: requiredText('body'),
    );
  }
}

final profileNoticeProvider = FutureProvider.autoDispose<ProfileNotice>((
  ref,
) async {
  final ApiClient client = ref.watch(apiClientProvider);
  var disposed = false;
  ref.onDispose(() => disposed = true);
  return loadProfileNotice(
    fetch: () => client
        .get<Map<String, dynamic>>(ApiPaths.authOnboardingProfileNotice)
        .timeout(const Duration(seconds: 12)),
    cancelled: () => disposed,
  );
});

Future<ProfileNotice> loadProfileNotice({
  required Future<Map<String, dynamic>> Function() fetch,
  bool Function()? cancelled,
  Future<void> Function()? retryDelay,
}) async {
  for (var attempt = 0; ; attempt++) {
    try {
      return ProfileNotice.fromJson(await fetch());
    } catch (error) {
      final kind = AppFailure.from(error).kind;
      final transient =
          kind == AppFailureKind.network ||
          kind == AppFailureKind.timeout ||
          kind == AppFailureKind.server;
      if (!transient || attempt != 0 || cancelled?.call() == true) rethrow;
      await (retryDelay?.call() ??
          Future<void>.delayed(const Duration(milliseconds: 750)));
      if (cancelled?.call() == true) rethrow;
    }
  }
}
