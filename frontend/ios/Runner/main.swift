import FirebaseCore
import UIKit

NSLog("AveliFirebaseBootstrap: FirebaseApp.configure() begin before UIApplicationMain")
FirebaseApp.configure()
NSLog("AveliFirebaseBootstrap: FirebaseApp.configure() completed before UIApplicationMain")

UIApplicationMain(
  CommandLine.argc,
  CommandLine.unsafeArgv,
  nil,
  NSStringFromClass(AppDelegate.self)
)
