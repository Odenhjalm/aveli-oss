import 'quarter_review_dialog.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:http/http.dart' as http;
import 'package:web/web.dart' as web;
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';

import 'package:aveli/shared/widgets/gradient_button.dart';

const _exerciseGradient = LinearGradient(
  colors: [Color(0xff0b737a), Color(0xff365f92), Color(0xff71409b)],
);

const _cream = Color(0xfff8f8f1);
const _ink = Color(0xff16283d);

ThemeData _reviewTheme() {
  final scheme = ColorScheme.fromSeed(
    seedColor: const Color(0xff0b737a),
    surface: _cream,
  );
  return ThemeData(colorScheme: scheme, useMaterial3: true);
}

const _path = '/_aveli/quarter-exercise';

final _exercise = FutureProvider.autoDispose.family<String?, bool>((
  ref,
  open,
) async {
  final session = ref.watch(authSessionScopeProvider);
  if (!session.isAuthenticated) return null;
  final token = await ref.watch(authRepositoryProvider).currentToken();
  if (token == null) return null;
  final url = Uri.base.resolve(open ? _path : '$_path?view=navigation');
  final response = await http.get(
    url,
    headers: {'Authorization': 'Bearer $token'},
  );
  if (!open && response.statusCode == 204) return '';
  if (open &&
      response.statusCode == 200 &&
      response.headers['content-type']?.startsWith('text/html') == true) {
    return response.body;
  }
  return null;
});

class QuarterExerciseEntry extends ConsumerWidget {
  const QuarterExerciseEntry({super.key});
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final session = ref.watch(authSessionScopeProvider);
    final allowed = ref.watch(_exercise(false));
    if (!session.isAuthenticated ||
        allowed.isLoading ||
        allowed.hasError ||
        allowed.asData?.value == null) {
      return const SizedBox.shrink();
    }
    return GradientButton.icon(
      gradient: _exerciseGradient,
      icon: const Icon(Icons.receipt_long_outlined, color: Colors.white),
      label: const Text(
        'Kvartalsavstämning · övning',
        style: TextStyle(color: Colors.white),
      ),
      onPressed: () => showDialog<void>(
        context: context,
        builder: (context) => _Sheet(sessionKey: session.cacheKey),
      ),
    );
  }
}

class _Sheet extends ConsumerWidget {
  const _Sheet({required this.sessionKey});
  final String? sessionKey;
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final session = ref.watch(authSessionScopeProvider);
    final same = session.isAuthenticated && session.cacheKey == sessionKey;
    return Dialog.fullscreen(
      child: Scaffold(
        backgroundColor: _cream,
        appBar: AppBar(
          title: const Text('Aveli'),
          actions: [
            if (same && ref.watch(_exercise(true)).asData?.value != null)
              Padding(
                padding: const EdgeInsets.symmetric(
                  horizontal: 12,
                  vertical: 6,
                ),
                child: GradientButton.icon(
                  gradient: _exerciseGradient,
                  icon: const Icon(
                    Icons.edit_calendar_outlined,
                    color: Colors.white,
                  ),
                  label: const Text(
                    'Min avstämning',
                    style: TextStyle(color: Colors.white),
                  ),
                  onPressed: () => showDialog<void>(
                    context: context,
                    barrierDismissible: false,
                    builder: (_) => Theme(
                      data: _reviewTheme(),
                      child: QuarterReviewDialog(sessionKey: sessionKey!),
                    ),
                  ),
                ),
              ),
          ],
          foregroundColor: _ink,
          backgroundColor: _cream,
          surfaceTintColor: Colors.transparent,
          leading: CloseButton(onPressed: () => Navigator.pop(context)),
        ),
        body: same
            ? ref
                  .watch(_exercise(true))
                  .when(
                    skipLoadingOnReload: false,
                    skipLoadingOnRefresh: false,
                    loading: () =>
                        const Center(child: CircularProgressIndicator()),
                    error: (_, _) => const Center(
                      child: Text(
                        'Vyn kunde inte öppnas. Stäng och försök igen.',
                      ),
                    ),
                    data: (html) => html == null
                        ? const Center(
                            child: Text('Vyn är inte tillgänglig för kontot.'),
                          )
                        : HtmlElementView.fromTagName(
                            tagName: 'iframe',
                            onElementCreated: (node) {
                              final frame = node as web.HTMLIFrameElement;
                              frame.setAttribute('sandbox', 'allow-scripts');
                              frame.setAttribute(
                                'title',
                                'Syntetiska bokningar för kvartalsavstämning',
                              );
                              frame.style.cssText =
                                  'width:100%;height:100%;border:0;';
                              frame.setAttribute('srcdoc', html);
                            },
                          ),
                  )
            : const Center(child: Text('Sessionen har avslutats.')),
      ),
    );
  }
}
