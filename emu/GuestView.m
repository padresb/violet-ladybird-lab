// Optional read-only display of a VioletOS emulator's 720 x 1600 BGRA scanout.
// Standard output carries only the six-byte VioletOS touch packets.
#import <AppKit/AppKit.h>
#import <sys/mman.h>
#import <sys/stat.h>
#import <unistd.h>

enum { W = 720, H = 1600, SIZE = W * H * 4 };
static const uint8_t *scanout;
static pid_t parent;

static CGImageRef guestImage(void) {
    // Snapshot so AppKit can keep drawing while the guest updates its surface.
    CFDataRef frame = CFDataCreate(NULL, scanout, SIZE);
    CGDataProviderRef source = CGDataProviderCreateWithCFData(frame);
    CGColorSpaceRef space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGImageRef image = CGImageCreate(W, H, 8, 32, W * 4, space,
          kCGBitmapByteOrder32Little | kCGImageAlphaNoneSkipFirst,
          source, NULL, true, kCGRenderingIntentDefault);
    CGColorSpaceRelease(space);
    CGDataProviderRelease(source);
    CFRelease(frame);
    return image;
}

static void touch(NSPoint at, NSSize size) {
    if (size.width < 1 || size.height < 1) return;
    int x = MIN(W - 1, MAX(0, (int)(at.x * W / size.width)));
    int y = MIN(H - 1, MAX(0, (int)((size.height - at.y) * H / size.height)));
    uint8_t packet[6] = {9, x >> 4, y >> 4, ((x & 15) << 4) | (y & 15), 1, 1};
    if (write(STDOUT_FILENO, packet, sizeof packet) != sizeof packet) _exit(1);
}

static void lift(void) {
    const uint8_t packet[6] = {0};
    if (write(STDOUT_FILENO, packet, sizeof packet) != sizeof packet) _exit(1);
}

@interface GuestView : NSView <NSWindowDelegate>
@property (nonatomic) BOOL touching;
@end

@implementation GuestView
- (void)drawRect:(NSRect)dirty {
    CGImageRef frame = guestImage();
    CGContextDrawImage(NSGraphicsContext.currentContext.CGContext, self.bounds, frame);
    CGImageRelease(frame);
}
- (void)mouseDown:(NSEvent *)e {
    self.touching = YES;
    touch([self convertPoint:e.locationInWindow fromView:nil], self.bounds.size);
}
- (void)mouseDragged:(NSEvent *)e {
    if (self.touching) touch([self convertPoint:e.locationInWindow fromView:nil], self.bounds.size);
}
- (void)endTouch {
    if (self.touching) lift();
    self.touching = NO;
}
- (void)mouseUp:(NSEvent *)event { [self endTouch]; }
- (void)windowDidResignKey:(NSNotification *)notification { [self endTouch]; }
- (void)windowWillClose:(NSNotification *)notification {
    [self endTouch];
    [NSApp terminate:nil];
}
- (void)refresh:(NSTimer *)timer {
    if (getppid() != parent) [NSApp terminate:nil];
    if (self.window.occlusionState & NSWindowOcclusionStateVisible) self.needsDisplay = YES;
}
@end

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        if (argc != 3 && argc != 4) return 2;
        parent = getppid();
        int fd = atoi(argv[1]);
        off_t offset = strtoll(argv[2], NULL, 10);
        struct stat image;
        if (fd < 3 || offset < 0 || fstat(fd, &image) || image.st_size - offset < SIZE) return 3;
        scanout = mmap(NULL, SIZE, PROT_READ, MAP_SHARED, fd, offset);
        close(fd);
        if (scanout == MAP_FAILED) return 4;
        if (argc == 4) {
            // Headless check of the raw image and input protocol. Never creates an NSApplication.
            if (strcmp(argv[3], "--check")) return 5;
            CGImageRef frame = guestImage();
            if (!frame || CGImageGetWidth(frame) != W || CGImageGetHeight(frame) != H) return 6;
            CGImageRelease(frame);
            touch(NSMakePoint(180, 146), NSMakeSize(360, 800));
            usleep(150000);
            lift();
            return 0;
        }
        [NSApplication sharedApplication];
        [NSApp setActivationPolicy:NSApplicationActivationPolicyRegular];
        NSMenu *menu = [NSMenu new];
        NSMenuItem *item = [NSMenuItem new];
        item.submenu = [NSMenu new];
        [item.submenu addItemWithTitle:@"Close Simulator" action:@selector(terminate:) keyEquivalent:@"q"];
        [menu addItem:item];
        NSApp.mainMenu = menu;
        CGFloat scale = MIN(0.6, (NSScreen.mainScreen.visibleFrame.size.height - 80) / H);
        NSRect bounds = NSMakeRect(0, 0, floor(H * scale) * W / H, floor(H * scale));
        NSWindow *window = [[NSWindow alloc] initWithContentRect:bounds
           styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable |
                     NSWindowStyleMaskMiniaturizable | NSWindowStyleMaskResizable
           backing:NSBackingStoreBuffered defer:NO];
        GuestView *view = [[GuestView alloc] initWithFrame:bounds];
        window.releasedWhenClosed = NO;
        window.title = @"VioletOS · Isolated Simulator";
        window.contentView = view;
        window.contentAspectRatio = NSMakeSize(W, H);
        window.contentMinSize = NSMakeSize(180, 400);
        window.delegate = view;
        [window center];
        [window makeKeyAndOrderFront:nil];
        [NSApp activate];
        NSTimer *timer = [NSTimer timerWithTimeInterval:1.0 / 30 target:view
            selector:@selector(refresh:) userInfo:nil repeats:YES];
        [NSRunLoop.mainRunLoop addTimer:timer forMode:NSRunLoopCommonModes];
        [NSApp run];
        [timer invalidate];
        [window orderOut:nil];
    }
    return 0;
}
