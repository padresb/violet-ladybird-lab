// A native progress window for the local VioletOS lab. The web engine stays in the guest.
#import <AppKit/AppKit.h>

static NSURL *root(void) {
    return NSBundle.mainBundle.bundleURL.URLByDeletingLastPathComponent;
}

static NSTask *runner(BOOL browser, BOOL check) {
    NSTask *task = NSTask.new;
    task.currentDirectoryURL = root();
    task.executableURL = [NSURL fileURLWithPath:@"/usr/bin/python3"];
    NSMutableArray *args = [@[@"-B", @"-s", @"tools/launch.py", browser ? @"browser" : @"dashboard"] mutableCopy];
    if (check) [args addObject:@"--check"];
    task.arguments = args;
    task.environment = @{@"PATH": @"/usr/bin:/bin:/usr/sbin:/sbin", @"HOME": NSHomeDirectory(),
                         @"TMPDIR": NSTemporaryDirectory(), @"LANG": @"en_US.UTF-8",
                         @"PYTHONNOUSERSITE": @"1", @"PYTHONUNBUFFERED": @"1"};
    task.standardInput = NSFileHandle.fileHandleWithNullDevice;
    return task;
}

static NSString *transfer(NSString *line, BOOL engine) {
    if (![line hasPrefix:@"Transfer "]) return nil;
    NSArray *bytes = [[[line substringFromIndex:9] stringByReplacingOccurrencesOfString:@"," withString:@""]
                        componentsSeparatedByString:@"/"];
    if (bytes.count != 2) return nil;
    double done = [bytes[0] doubleValue], total = [bytes[1] doubleValue];
    if (total < 1 || done < 0 || done > total) return nil;
    return [NSString stringWithFormat:@"Installing %@   ·   %.0f of %.0f MB",
             engine ? @"Ladybird" : @"the demo", done / 1e6, total / 1e6];
}

@interface Lab : NSObject <NSApplicationDelegate, NSWindowDelegate>
@end

@implementation Lab {
    NSWindow *panel;
    NSSegmentedControl *mode;
    NSTextField *status, *note, *clock;
    NSProgressIndicator *progress;
    NSButton *action, *results;
    NSTask *task;
    NSDate *began;
    NSTimer *timer;
    BOOL engine, stopping, quitting;
    NSURL *folder;
    NSString *failure;
}

- (NSTextField *)label:(NSString *)text frame:(NSRect)frame size:(CGFloat)size bold:(BOOL)bold {
    NSTextField *l = [NSTextField wrappingLabelWithString:text];
    l.frame = frame;
    l.font = [NSFont systemFontOfSize:size weight:bold ? NSFontWeightSemibold : NSFontWeightRegular];
    l.textColor = bold ? NSColor.labelColor : NSColor.secondaryLabelColor;
    [panel.contentView addSubview:l];
    return l;
}

- (void)applicationDidFinishLaunching:(NSNotification *)n {
    NSMenu *main = NSMenu.new, *file = NSMenu.new;
    NSMenuItem *app = NSMenuItem.new;
    app.submenu = file;
    [file addItemWithTitle:@"Quit Violet Lab" action:@selector(terminate:) keyEquivalent:@"q"];
    [main addItem:app];
    NSApp.mainMenu = main;
    panel = [[NSWindow alloc] initWithContentRect:NSMakeRect(0,0,476,312)
             styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskMiniaturizable
             backing:NSBackingStoreBuffered defer:NO];
    panel.title = @"Violet Lab";
    panel.releasedWhenClosed = NO;
    panel.delegate = self;
    [self label:@"Home Assistant on VioletOS" frame:NSMakeRect(24,253,425,34) size:23 bold:YES];
    [self label:@"Offline demo with simulated devices. Never enter credentials."
          frame:NSMakeRect(25,224,431,26) size:13 bold:NO];
    mode = [NSSegmentedControl segmentedControlWithLabels:@[@"Dashboard", @"Full browser"]
                  trackingMode:NSSegmentSwitchTrackingSelectOne target:self action:@selector(modeChanged:)];
    mode.frame = NSMakeRect(21,184,434,32);
    mode.selectedSegment = 0;
    mode.segmentDistribution = NSSegmentDistributionFillEqually;
    [panel.contentView addSubview:mode];
    status = [self label:@"" frame:NSMakeRect(25,140,367,23) size:14 bold:YES];
    clock = [self label:@"" frame:NSMakeRect(392,140,60,23) size:13 bold:NO];
    clock.alignment = NSTextAlignmentRight;
    clock.font = [NSFont monospacedDigitSystemFontOfSize:13 weight:NSFontWeightRegular];
    progress = [[NSProgressIndicator alloc] initWithFrame:NSMakeRect(25,131,426,8)];
    progress.style = NSProgressIndicatorStyleBar;
    progress.indeterminate = YES;
    progress.displayedWhenStopped = NO;
    [panel.contentView addSubview:progress];
    note = [self label:@"" frame:NSMakeRect(25,62,426,56) size:13 bold:NO];
    results = [NSButton buttonWithTitle:@"Show results" target:self action:@selector(showResults:)];
    results.frame = NSMakeRect(18,15,123,36);
    results.hidden = YES;
    [panel.contentView addSubview:results];
    action = [NSButton buttonWithTitle:@"Start simulator" target:self action:@selector(toggle:)];
    action.frame = NSMakeRect(296,15,162,36);
    action.keyEquivalent = @"\r";
    [panel.contentView addSubview:action];
    [self modeChanged:nil];
    [panel center];
    [panel makeKeyAndOrderFront:nil];
    [NSApp activate];
}

- (void)modeChanged:(id)sender {
    status.stringValue = mode.selectedSegment ? @"Ladybird with browser controls" : @"Home Assistant without the address bar";
    note.stringValue = @"Each run starts a fresh simulator and takes about 2–4 minutes. Click to tap, drag to scroll and click the brightness bar to set a level.";
}
- (void)showResults:(id)sender {
    if (folder) [NSWorkspace.sharedWorkspace openURL:folder];
}
- (void)updateClock:(NSTimer *)t {
    int s = (int)(-began.timeIntervalSinceNow);
    clock.stringValue = [NSString stringWithFormat:@"%d:%02d",s/60,s%60];
}
- (void)line:(NSString *)line {
    if (stopping) return;
    NSString *update = transfer(line,engine);
    if (update) status.stringValue = update;
    else if ([line hasPrefix:@"Verified "]) status.stringValue = @"Checking the simulator image…";
    else if ([line hasPrefix:@"Results: "]) {
        NSURL *url = [NSURL fileURLWithPath:[line substringFromIndex:9] isDirectory:YES];
        NSString *prefix = [[root() URLByAppendingPathComponent:@"results"].path stringByAppendingString:@"/"];
        if ([url.URLByStandardizingPath.path hasPrefix:prefix]) {folder = url; results.hidden = NO;}
        status.stringValue = @"Booting an isolated VioletOS guest…";
    } else if ([line hasPrefix:@"Guest fixture ready"]) {
        engine = YES;
        status.stringValue = @"Preparing Ladybird…";
    } else if ([line hasPrefix:@"Launch "]) {
        status.stringValue = @"Starting Ladybird inside VioletOS…";
    } else if ([line hasPrefix:@"Opening the isolated"]) {
        [progress stopAnimation:nil];
        status.stringValue = @"Simulator running";
        note.stringValue = @"Allow the dashboard to finish loading. Click to tap and drag to scroll. Close the simulator window to discard this session.";
    } else if ([line containsString:@"Error: "] || [line containsString:@"No active display"]) {
        failure = line;
    }
}
- (void)finish:(int)code {
    task = nil;
    [timer invalidate];
    [progress stopAnimation:nil];
    if (quitting) { [NSApp replyToApplicationShouldTerminate:YES]; return; }
    BOOL failed = code && !stopping;
    status.stringValue = failed ? @"Couldn’t start the simulator" : stopping ? @"Simulator stopped" : @"Session closed";
    note.stringValue = failed ? (failure ?: @"Check that the lab is built and the app is still in its original folder. Run the matching .command file for details.") :
        @"The temporary guest has been discarded. Captures and diagnostic logs stay in the results folder.";
    mode.enabled = YES;
    action.title = @"Start simulator";
    action.keyEquivalent = @"\r";
    action.enabled = YES;
    stopping = NO;
    [panel makeKeyAndOrderFront:nil];
}
- (void)stop {
    if (stopping) return;
    stopping = YES;
    status.stringValue = @"Closing the temporary guest…";
    action.enabled = NO;
    if (task.running) [task terminate];
}
- (void)toggle:(id)sender {
    if (task) { [self stop]; return; }
    task = runner(mode.selectedSegment == 1, NO);
    NSPipe *output = [NSPipe pipe];
    task.standardOutput = output;
    task.standardError = output;
    failure = nil; folder = nil; engine = NO;
    results.hidden = YES;
    mode.enabled = NO;
    action.title = @"Stop";
    action.keyEquivalent = @"";
    status.stringValue = @"Verifying the demo and browser…";
    note.stringValue = @"A new window will display the guest’s screen. JavaScript and page rendering run inside VioletOS.";
    [progress startAnimation:nil];
    began = NSDate.date;
    [self updateClock:nil];
    timer = [NSTimer scheduledTimerWithTimeInterval:1 target:self selector:@selector(updateClock:) userInfo:nil repeats:YES];
    NSError *err;
    if (![task launchAndReturnError:&err]) {failure = err.localizedDescription; [self finish:1]; return;}
    NSTask *running = task;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0), ^{
        FILE *reader = fdopen(dup(output.fileHandleForReading.fileDescriptor), "r");
        if (reader) {
            char *row = NULL;
            size_t cap = 0;
            while (getline(&row, &cap, reader) >= 0) @autoreleasepool {
                NSString *line = [[NSString stringWithUTF8String:row] stringByTrimmingCharactersInSet:NSCharacterSet.newlineCharacterSet];
                if (line.length) dispatch_async(dispatch_get_main_queue(), ^{[self line:line];});
            }
            free(row);
            fclose(reader);
        } else if (running.running) [running terminate];
        [running waitUntilExit];
        dispatch_async(dispatch_get_main_queue(), ^{[self finish:running.terminationStatus];});
    });
}
- (BOOL)windowShouldClose:(NSWindow *)sender {
    [NSApp terminate:nil];
    return NO;
}
- (NSApplicationTerminateReply)applicationShouldTerminate:(NSApplication *)sender {
    if (!task) return NSTerminateNow;
    quitting = YES;
    [self stop];
    return NSTerminateLater;
}
@end

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        if (argc == 2 && !strcmp(argv[1], "--check")) {
            if (![transfer(@"Transfer 17,039,360/37,421,056",NO) isEqual:@"Installing the demo   ·   17 of 37 MB"] ||
                transfer(@"Transfer 3/0",YES) || transfer(@"Boot in 3s",NO)) return 2;
            for (int i=0; i<2; ++i) {
                NSTask *child = runner(i != 0,YES);
                NSError *error;
                if (![child launchAndReturnError:&error]) { NSLog(@"%@",error); return 1; }
                [child waitUntilExit];
                if (child.terminationStatus) return child.terminationStatus;
            }
            return 0;
        }
        [NSApplication sharedApplication];
        [NSApp setActivationPolicy:NSApplicationActivationPolicyRegular];
        Lab *delegate = Lab.new;
        NSApp.delegate = delegate;
        [NSApp run];
    }
    return 0;
}
