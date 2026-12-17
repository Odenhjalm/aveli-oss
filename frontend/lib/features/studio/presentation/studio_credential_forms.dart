import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/features/assessments/data/assessment_models.dart'
    show SurfaceTextBundle;
import 'package:aveli/features/studio/application/studio_assessment_providers.dart';
import 'package:aveli/features/studio/data/studio_assessment_models.dart';
import 'package:aveli/features/studio/presentation/studio_assessment_async.dart';

class CredentialDefinitionForms extends StatefulWidget {
  const CredentialDefinitionForms({
    super.key,
    required this.definition,
    required this.text,
    required this.busy,
    required this.onSubmit,
  });

  final StudioCredentialDefinition? definition;
  final SurfaceTextBundle text;
  final bool busy;
  final ValueChanged<StudioCredentialDefinitionPutRequest> onSubmit;

  @override
  State<CredentialDefinitionForms> createState() =>
      _CredentialDefinitionFormsState();
}

class _CredentialDefinitionFormsState extends State<CredentialDefinitionForms> {
  final TextEditingController _title = TextEditingController();

  @override
  void initState() {
    super.initState();
    _title.text = widget.definition?.title ?? '';
  }

  @override
  void didUpdateWidget(CredentialDefinitionForms oldWidget) {
    super.didUpdateWidget(oldWidget);
    final previousTitle = oldWidget.definition?.title ?? '';
    final nextTitle = widget.definition?.title ?? '';
    if (nextTitle != previousTitle &&
        (_title.text.isEmpty || _title.text == previousTitle)) {
      _title.text = nextTitle;
    }
  }

  @override
  void dispose() {
    _title.dispose();
    super.dispose();
  }

  StudioCredentialDefinitionPutRequest? _request({bool? qa}) {
    final definition = widget.definition;
    final title = _title.text.trim().isNotEmpty
        ? _title.text.trim()
        : definition?.title;
    if (title == null || title.isEmpty) {
      return null;
    }
    return StudioCredentialDefinitionPutRequest(
      title: title,
      qualityAssuranceConfirmed:
          qa ?? (definition?.isQualityAssuranceConfirmed ?? false),
    );
  }

  @override
  Widget build(BuildContext context) {
    final text = widget.text;
    final t = Theme.of(context).textTheme;
    final definition = widget.definition;
    final signatureReadOnly = definition != null && definition.signatureLocked;
    final lockedText = signatureReadOnly
        ? text.textOrNull(
            StudioAssessmentTextIds.signatureRefusedSignatureLocked,
          )
        : null;
    return Column(
      key: const ValueKey<String>('credential-definition-forms'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (_request() == null)
          if (text.textOrNull('assessment.studio.definition.complete')
              case final message?)
            Padding(
              padding: const EdgeInsets.only(bottom: 12),
              child: Text(
                message,
                key: const ValueKey('credential-definition-help'),
              ),
            ),
        Text(
          text.text(StudioAssessmentTextIds.signatureTitle),
          style: t.titleSmall?.copyWith(fontWeight: FontWeight.w700),
        ),
        Text(
          definition?.examinerSignatureName ??
              text.text(StudioAssessmentTextIds.signatureLabel),
          key: const ValueKey<String>('credential-signature-text'),
          style: t.bodyMedium,
        ),
        if (lockedText != null)
          Text(
            lockedText,
            key: const ValueKey<String>('credential-signature-locked'),
            style: t.bodySmall,
          ),
        const SizedBox(height: 12),
        Text(
          text.text(StudioAssessmentTextIds.titleTitle),
          style: t.titleSmall?.copyWith(fontWeight: FontWeight.w700),
        ),
        Text(text.text(StudioAssessmentTextIds.titleBody), style: t.bodySmall),
        if (definition != null) ...[
          Text(definition.presentation.text('title'), style: t.bodyMedium),
          Text(
            text.text(
              definition.isTitleApproved
                  ? StudioAssessmentTextIds.titleApproved
                  : StudioAssessmentTextIds.titlePending,
            ),
            key: const ValueKey<String>('credential-title-status'),
            style: t.bodySmall,
          ),
        ],
        if (definition == null || !definition.isTitleApproved) ...[
          Row(
            children: [
              Text(
                text.text(StudioAssessmentTextIds.titlePrefix),
                style: t.bodyMedium,
              ),
              const SizedBox(width: 8),
              Expanded(
                child: TextField(
                  key: const ValueKey<String>('credential-title-field'),
                  controller: _title,
                  enabled: !widget.busy,
                  decoration: InputDecoration(
                    labelText: text.text(StudioAssessmentTextIds.titleLabel),
                  ),
                  onChanged: (_) => setState(() {}),
                ),
              ),
            ],
          ),
          TextButton(
            key: const ValueKey<String>('credential-title-submit'),
            onPressed: widget.busy || _request() == null
                ? null
                : () => widget.onSubmit(_request()!),
            child: Text(text.text(StudioAssessmentTextIds.titleSubmit)),
          ),
        ],
        const SizedBox(height: 8),
        CheckboxListTile(
          key: const ValueKey<String>('credential-qa-checkbox'),
          value: definition?.isQualityAssuranceConfirmed ?? false,
          onChanged:
              widget.busy ||
                  (definition?.isQualityAssuranceConfirmed ?? false) ||
                  _request(qa: true) == null
              ? null
              : (value) {
                  if (value == true) {
                    widget.onSubmit(_request(qa: true)!);
                  }
                },
          controlAffinity: ListTileControlAffinity.leading,
          contentPadding: EdgeInsets.zero,
          title: Text(text.text(StudioAssessmentTextIds.qaCheckbox)),
        ),
      ],
    );
  }
}

class CredentialResultsSection extends ConsumerWidget {
  const CredentialResultsSection({
    super.key,
    required this.courseFamilyId,
    required this.text,
  });

  final String courseFamilyId;
  final SurfaceTextBundle text;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final state = ref.watch(studioCredentialResultsProvider(courseFamilyId));
    final results = state.valueOrNull;
    if (state.hasError || results == null) {
      return StudioAsyncState(
        text: text,
        loading: state.isLoading,
        error: state.error,
        onRetry: () =>
            ref.invalidate(studioCredentialResultsProvider(courseFamilyId)),
      );
    }
    final t = Theme.of(context).textTheme;
    return Column(
      key: const ValueKey<String>('credential-results'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          text.text(StudioAssessmentTextIds.resultsSubtests),
          key: const ValueKey<String>('credential-results-subtests'),
          style: t.bodyMedium,
        ),
        Text('${results.passedSubtests}', style: t.bodyMedium),
        Text(
          text.text(StudioAssessmentTextIds.resultsCredentials),
          key: const ValueKey<String>('credential-results-credentials'),
          style: t.bodyMedium,
        ),
        Text('${results.issuedCredentials}', style: t.bodyMedium),
        Text(
          text.text(StudioAssessmentTextIds.resultsHolders),
          style: t.bodyMedium?.copyWith(fontWeight: FontWeight.w700),
        ),
        for (final name in results.holderNames)
          Text(
            name,
            key: ValueKey<String>('credential-holder-$name'),
            style: t.bodySmall,
          ),
      ],
    );
  }
}
