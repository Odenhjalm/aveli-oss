import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/api_paths.dart';
import 'package:aveli/api/public_content_api_client.dart';
import 'package:aveli/features/assessments/application/assessment_presentation_provider.dart';
import 'package:aveli/features/assessments/data/verification_answer.dart';
import 'package:aveli/features/assessments/presentation/assessment_async_view.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:aveli/shared/widgets/glass_card.dart';

final credentialVerificationProvider =
    AutoDisposeFutureProvider.family<CredentialVerificationAnswer, String>((
      ref,
      number,
    ) async {
      await ref.watch(assessmentPresentationTextsProvider.future);
      final client = ref.watch(publicContentApiClientProvider);
      try {
        final response = await client.raw.get<Object?>(
          ApiPaths.credentialVerify(number),
        );
        final answer = CredentialVerificationAnswer.fromResponse(response.data);
        if (answer.credentialNumber != number.trim().toUpperCase()) {
          throw StateError(
            'Verification response does not match requested number',
          );
        }
        return answer;
      } on DioException catch (error) {
        if (error.response?.statusCode == 404) {
          throw CredentialVerificationNotFound.fromResponse(
            error.response?.data,
          );
        }
        rethrow;
      }
    });

class CredentialVerifyPage extends StatelessWidget {
  const CredentialVerifyPage({super.key, required this.credentialNumber});
  final String credentialNumber;

  @override
  Widget build(BuildContext context) => AppScaffold(
    title: '',
    neutralBackground: true,
    body: CredentialVerifyView(credentialNumber: credentialNumber),
  );
}

class CredentialVerifyView extends ConsumerWidget {
  const CredentialVerifyView({super.key, required this.credentialNumber});
  final String credentialNumber;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final neutral = ref.watch(assessmentPresentationTextsProvider).valueOrNull;
    final response = ref.watch(
      credentialVerificationProvider(credentialNumber),
    );
    void retry() {
      if (ref.read(assessmentPresentationTextsProvider).hasError) {
        ref.invalidate(assessmentPresentationTextsProvider);
      }
      ref.invalidate(credentialVerificationProvider(credentialNumber));
    }

    return response.when(
      skipLoadingOnRefresh: false,
      loading: () => AssessmentAsyncView(
        key: const ValueKey<String>('credential-verify-loading'),
        text: neutral,
        textId: 'credential.verify.loading',
        loading: true,
      ),
      error: (error, _) {
        if (error is CredentialVerificationNotFound) {
          return Material(
            color: Colors.white,
            child: Center(
              key: const ValueKey<String>('credential-verify-not-found'),
              child: Text(error.message, textAlign: TextAlign.center),
            ),
          );
        }
        final unavailable =
            error is DioException && error.response?.statusCode == 410;
        return AssessmentAsyncView(
          key: const ValueKey<String>('credential-verify-failed'),
          text: neutral,
          textId: unavailable
              ? 'credential.verify.unavailable'
              : 'credential.verify.load_failed',
          onRetry: retry,
          retryTextId: 'credential.verify.retry',
        );
      },
      data: (answer) {
        try {
          answer.validatePresentation();
          if (answer.credentialNumber !=
              credentialNumber.trim().toUpperCase()) {
            throw StateError(
              'Verification response does not match requested number',
            );
          }
        } catch (_) {
          return AssessmentAsyncView(
            key: const ValueKey<String>('credential-verify-failed'),
            text: neutral,
            textId: 'credential.verify.load_failed',
            onRetry: retry,
            retryTextId: 'credential.verify.retry',
          );
        }
        return _Answer(answer: answer);
      },
    );
  }
}

class _Answer extends StatelessWidget {
  const _Answer({required this.answer});
  final CredentialVerificationAnswer answer;

  @override
  Widget build(BuildContext context) {
    final text = answer.text;
    final t = Theme.of(context).textTheme;
    final family = answer.presentation.optional('family');
    final holder = answer.presentation.optional('holder');
    return ListView(
      key: const ValueKey<String>('credential-verify'),
      padding: const EdgeInsets.fromLTRB(16, 16, 16, 24),
      children: [
        GlassCard(
          opacity: 1,
          padding: const EdgeInsets.all(20),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                text.text(CredentialVerifyTextIds.title),
                style: t.labelLarge,
              ),
              const SizedBox(height: 8),
              Text(
                answer.title,
                key: const ValueKey<String>('credential-verify-title'),
                style: t.titleLarge?.copyWith(fontWeight: FontWeight.w700),
              ),
              const SizedBox(height: 8),
              Text(
                text.text(
                  answer.isRevoked
                      ? CredentialVerifyTextIds.revoked
                      : CredentialVerifyTextIds.valid,
                ),
                key: const ValueKey<String>('credential-verify-status'),
                style: t.bodyMedium,
              ),
              if (!answer.isRevoked)
                Text(
                  text.text(CredentialVerifyTextIds.statusValid),
                  style: t.bodyMedium?.copyWith(fontWeight: FontWeight.w700),
                ),
              Text(answer.credentialNumber, style: t.bodyMedium),
              if (family != null) ...[
                const SizedBox(height: 8),
                Text(
                  family,
                  key: const ValueKey<String>('credential-verify-family'),
                  style: t.bodyMedium,
                ),
              ],
              const SizedBox(height: 4),
              Text(
                answer.presentation.text('issued'),
                key: const ValueKey<String>('credential-verify-issued'),
                style: t.bodyMedium,
              ),
              if (holder != null) ...[
                const SizedBox(height: 4),
                Text(
                  holder,
                  key: const ValueKey<String>('credential-verify-holder'),
                  style: t.bodyMedium,
                ),
              ],
            ],
          ),
        ),
      ],
    );
  }
}
