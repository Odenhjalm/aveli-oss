import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/core/auth/auth_http_observer.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/data/models/profile.dart';

enum InvitationEntryAction {
  createPassword,
  authenticate,
  continueInvitation,
  accountMismatch,
  expired,
  unavailable,
}

@immutable
class InvitationEntryResponse {
  const InvitationEntryResponse({
    required this.valid,
    required this.expired,
    required this.redeemed,
    required this.requiresAuth,
    required this.email,
    required this.teacherDisplayName,
    required this.hasMembership,
    required this.hasCourseAccess,
    this.nextAction = InvitationEntryAction.unavailable,
    this.passwordResetAllowed = false,
  });

  final bool valid;
  final bool expired;
  final bool redeemed;
  final bool requiresAuth;
  final String email;
  final String teacherDisplayName;
  final bool hasMembership;
  final bool hasCourseAccess;
  final InvitationEntryAction nextAction;
  final bool passwordResetAllowed;

  factory InvitationEntryResponse.fromJson(Map<String, dynamic> json) {
    return InvitationEntryResponse(
      valid: json['valid'] == true,
      expired: json['expired'] == true,
      redeemed: json['redeemed'] == true,
      requiresAuth: json['requires_auth'] == true,
      email: json['email']?.toString() ?? '',
      teacherDisplayName: json['teacher_display_name']?.toString() ?? '',
      hasMembership: json['has_membership'] == true,
      hasCourseAccess: json['has_course_access'] == true,
      nextAction: switch (json['next_action']) {
        'create_password' => InvitationEntryAction.createPassword,
        'authenticate' => InvitationEntryAction.authenticate,
        'continue' => InvitationEntryAction.continueInvitation,
        'account_mismatch' => InvitationEntryAction.accountMismatch,
        'expired' => InvitationEntryAction.expired,
        _ => InvitationEntryAction.unavailable,
      },
      passwordResetAllowed: json['password_reset_allowed'] == true,
    );
  }
}

@immutable
class PendingInvitation {
  const PendingInvitation({
    required this.id,
    required this.teacherDisplayName,
    required this.hasMembership,
    required this.courseTitles,
    this.membershipDurationValue,
    this.membershipDurationUnit,
  });

  factory PendingInvitation.fromJson(Map<String, dynamic> json) {
    final id = json['invitation_id'];
    if (id is! String || id.trim().isEmpty) {
      throw const FormatException('Inbjudans identitet saknas.');
    }
    final courses = json['courses'];
    if (courses is! List) {
      throw const FormatException('Inbjudans kurslista saknas.');
    }
    final duration = json['membership_duration'];
    return PendingInvitation(
      id: id,
      teacherDisplayName: json['teacher_display_name']?.toString() ?? '',
      hasMembership: json['has_membership'] == true,
      courseTitles: List.unmodifiable(
        courses.map((course) {
          if (course is! Map || course['title'] is! String) {
            throw const FormatException('Inbjudans kurs kunde inte läsas.');
          }
          return course['title'] as String;
        }),
      ),
      membershipDurationValue: duration is Map && duration['value'] is int
          ? duration['value'] as int
          : null,
      membershipDurationUnit: duration is Map
          ? duration['unit']?.toString()
          : null,
    );
  }

  final String id;
  final String teacherDisplayName;
  final bool hasMembership;
  final List<String> courseTitles;
  final int? membershipDurationValue;
  final String? membershipDurationUnit;
}

class AuthRepository {
  AuthRepository(this._client, this._tokens);

  final ApiClient _client;
  final TokenStorage _tokens;

  Future<void> login({required String email, required String password}) async {
    try {
      final data = await _client.post<Map<String, dynamic>>(
        ApiPaths.authLogin,
        body: {'email': email, 'password': password},
        skipAuth: true,
      );
      final accessToken = data['access_token'] as String?;
      final refreshToken = data['refresh_token'] as String?;
      if (accessToken == null || refreshToken == null) {
        throw const FormatException('Response lacks access_token');
      }
      await _tokens.saveTokens(
        accessToken: accessToken,
        refreshToken: refreshToken,
      );
    } on DioException catch (e) {
      debugPrint('Auth login failed: ${e.response?.data ?? e.message}');
      rethrow;
    }
  }

  Future<void> register({
    required String email,
    required String password,
  }) async {
    final data = await _client.post<Map<String, dynamic>>(
      ApiPaths.authRegister,
      body: {'email': email, 'password': password},
      skipAuth: true,
    );
    final accessToken = data['access_token'] as String?;
    final refreshToken = data['refresh_token'] as String?;
    if (accessToken == null || refreshToken == null) {
      throw const FormatException('Response lacks access_token');
    }
    await _tokens.saveTokens(
      accessToken: accessToken,
      refreshToken: refreshToken,
    );
  }

  Future<void> activateInvitation({
    required String token,
    required String password,
    bool Function()? shouldAcceptSession,
  }) => _submitInvitationActivation(
    token: token,
    password: password,
    shouldAcceptSession: shouldAcceptSession,
  );

  Future<void> continueInvitation({
    required String token,
    bool Function()? shouldAcceptSession,
  }) => _submitInvitationActivation(
    token: token,
    shouldAcceptSession: shouldAcceptSession,
  );

  Future<List<PendingInvitation>> getPendingInvitations() async {
    final data = await _client.get<Map<String, dynamic>>(
      ApiPaths.authInvitationsPending,
    );
    final invitations = data['invitations'];
    if (invitations is! List) {
      throw const FormatException('Inbjudningarna kunde inte läsas.');
    }
    return List.unmodifiable(
      invitations.map((invitation) {
        if (invitation is! Map<String, dynamic>) {
          throw const FormatException('Inbjudan kunde inte läsas.');
        }
        return PendingInvitation.fromJson(invitation);
      }),
    );
  }

  Future<void> acceptPendingInvitation({
    required String invitationId,
    bool Function()? shouldAcceptSession,
  }) async {
    final data = await _client.post<Map<String, dynamic>>(
      ApiPaths.authInvitationAccept(invitationId),
      extra: {kApiHandleForbiddenLocallyExtraKey: true},
    );
    await _saveInvitationSession(
      data,
      shouldAcceptSession: shouldAcceptSession,
    );
  }

  Future<void> _submitInvitationActivation({
    required String token,
    String? password,
    bool Function()? shouldAcceptSession,
  }) async {
    final data = await _client.post<Map<String, dynamic>>(
      ApiPaths.authInvitationsActivate,
      body: {'token': token, if (password != null) 'password': password},
      extra: {kApiHandleForbiddenLocallyExtraKey: true},
    );
    await _saveInvitationSession(
      data,
      shouldAcceptSession: shouldAcceptSession,
    );
  }

  Future<void> _saveInvitationSession(
    Map<String, dynamic> data, {
    bool Function()? shouldAcceptSession,
  }) async {
    final accessToken = data['access_token'] as String?;
    final refreshToken = data['refresh_token'] as String?;
    if (accessToken == null || refreshToken == null) {
      throw const FormatException('Response lacks access_token');
    }
    await _tokens.saveTokens(
      accessToken: accessToken,
      refreshToken: refreshToken,
      shouldAcceptSession: shouldAcceptSession,
    );
  }

  Future<void> requestPasswordReset(String email) async {
    try {
      await _client.post<Map<String, dynamic>>(
        ApiPaths.authRequestPasswordReset,
        body: {'email': email},
        skipAuth: true,
      );
    } on DioException catch (e) {
      debugPrint(
        'Password reset request failed: ${e.response?.data ?? e.message}',
      );
      rethrow;
    }
  }

  Future<void> requestInvitationPasswordReset({
    required String email,
    required String invitationToken,
  }) async {
    await _client.post<Map<String, dynamic>>(
      ApiPaths.authRequestPasswordReset,
      body: {'email': email, 'invitation_token': invitationToken},
      skipAuth: true,
    );
  }

  Future<void> sendVerificationEmail(String email) async {
    try {
      await _client.post<Map<String, dynamic>>(
        ApiPaths.authSendVerification,
        body: {'email': email},
        skipAuth: true,
      );
    } on DioException catch (e) {
      debugPrint(
        'Send verification email failed: ${e.response?.data ?? e.message}',
      );
      rethrow;
    }
  }

  Future<void> verifyEmail(String token) async {
    try {
      await _client.get<Map<String, dynamic>>(
        ApiPaths.authVerifyEmail,
        queryParameters: {'token': token},
        skipAuth: true,
      );
    } on DioException catch (e) {
      debugPrint('Email verification failed: ${e.response?.data ?? e.message}');
      rethrow;
    }
  }

  Future<void> resetPassword({
    required String token,
    required String newPassword,
  }) async {
    await resetPasswordWithContinuation(token: token, newPassword: newPassword);
  }

  Future<String?> resetPasswordWithContinuation({
    required String token,
    required String newPassword,
  }) async {
    try {
      final data = await _client.post<Map<String, dynamic>>(
        ApiPaths.authResetPassword,
        body: {'token': token, 'new_password': newPassword},
        skipAuth: true,
      );
      final continuation = data['invitation_entry_path'];
      if (continuation == null) return null;
      if (continuation is! String) {
        throw const FormatException('Ogiltig återgång till inbjudan.');
      }
      final uri = Uri.tryParse(continuation);
      if (uri == null ||
          uri.hasScheme ||
          uri.hasAuthority ||
          uri.hasQuery ||
          uri.hasFragment ||
          !uri.path.startsWith('/invite/') ||
          uri.pathSegments.length != 2 ||
          uri.pathSegments.first != 'invite' ||
          uri.pathSegments.last.isEmpty ||
          uri.pathSegments.last.contains('/') ||
          uri.pathSegments.last.contains('\\')) {
        throw const FormatException('Ogiltig återgång till inbjudan.');
      }
      return '/invite/${Uri.encodeComponent(uri.pathSegments.last)}';
    } on DioException catch (e) {
      debugPrint('Password reset failed: ${e.response?.data ?? e.message}');
      rethrow;
    }
  }

  Future<Profile> getCurrentProfile() async {
    final data = await _client.get<Map<String, dynamic>>(ApiPaths.authMe);
    return Profile.fromJson(data);
  }

  Future<Profile> createProfile({
    required String displayName,
    String? bio,
    String? profileNoticeTextVersion,
  }) async {
    final data = await _client.post<Map<String, dynamic>>(
      ApiPaths.authOnboardingCreateProfile,
      body: {
        'display_name': displayName,
        if (bio != null) 'bio': bio,
        if (profileNoticeTextVersion != null)
          'profile_notice_text_version': profileNoticeTextVersion,
      },
    );
    return Profile.fromJson(data);
  }

  Future<void> redeemReferral({required String code}) async {
    await _client.post<Map<String, dynamic>>(
      ApiPaths.referralsRedeem,
      body: {'code': code},
    );
  }

  @Deprecated(
    'Invitation v2 onboarding must use activateInvitation(token, password); '
    'legacy redeem is retained only for non-canonical compatibility checks.',
  )
  Future<void> redeemInvitation({required String code}) async {
    await _client.post<Map<String, dynamic>>(
      ApiPaths.invitationsRedeem,
      body: {'code': code},
    );
  }

  Future<InvitationEntryResponse> getInvitationEntryState(String token) {
    return _client.get<InvitationEntryResponse>(
      ApiPaths.invitationsEntry(token),
      parser: InvitationEntryResponse.fromJson,
      extra: {kApiHandleForbiddenLocallyExtraKey: true},
    );
  }

  Future<void> completeWelcome() async {
    final data = await _client.post<Map<String, dynamic>>(
      ApiPaths.authOnboardingComplete,
    );
    if (data['token_refresh_required'] == true) {
      final refreshToken = await _tokens.readRefreshToken();
      if (refreshToken == null || refreshToken.isEmpty) {
        throw UnauthorizedFailure(
          message: 'Sessionen kunde inte uppdateras. Logga in igen.',
        );
      }
      final refreshed = await _client.post<Map<String, dynamic>>(
        ApiPaths.authRefresh,
        body: {'refresh_token': refreshToken},
        skipAuth: true,
      );
      final accessToken = refreshed['access_token'] as String?;
      final nextRefreshToken = refreshed['refresh_token'] as String?;
      if (accessToken == null || nextRefreshToken == null) {
        throw UnexpectedFailure(
          message: 'Sessionen kunde inte uppdateras efter onboarding.',
        );
      }
      await _tokens.saveTokens(
        accessToken: accessToken,
        refreshToken: nextRefreshToken,
      );
    }
  }

  Future<void> logout() => _tokens.clear();

  Future<String?> currentToken() => _tokens.readAccessToken();
}

final tokenStorageProvider = Provider<TokenStorage>(
  (_) => const TokenStorage(),
);

final apiClientProvider = Provider<ApiClient>((ref) {
  final config = ref.watch(appConfigProvider);
  final tokens = ref.watch(tokenStorageProvider);
  final observer = ref.watch(authHttpObserverProvider);
  return ApiClient(
    baseUrl: config.apiBaseUrl,
    tokenStorage: tokens,
    authObserver: observer,
    betaFlags: config.betaFlags,
  );
});

final authRepositoryProvider = Provider<AuthRepository>((ref) {
  final client = ref.watch(apiClientProvider);
  final tokens = ref.watch(tokenStorageProvider);
  return AuthRepository(client, tokens);
});

final currentProfileProvider = FutureProvider.autoDispose<Profile?>((
  ref,
) async {
  final repo = ref.watch(authRepositoryProvider);
  final token = await repo.currentToken();
  if (token == null) {
    return null;
  }
  try {
    return await repo.getCurrentProfile();
  } on DioException catch (e) {
    if (e.response?.statusCode == 401) {
      await repo.logout();
      return null;
    }
    rethrow;
  }
});
