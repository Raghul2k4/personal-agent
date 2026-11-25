import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:personal_agent_mobile/main.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  SharedPreferences.setMockInitialValues({});

  testWidgets('shows the pairing screen when unpaired', (tester) async {
    await tester.pumpWidget(const CompanionApp());
    await tester.pumpAndSettle();

    expect(find.text('Pair with your desktop'), findsOneWidget);
    expect(find.byType(FilledButton), findsOneWidget);
  });
}
