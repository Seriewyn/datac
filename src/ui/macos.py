"""Set the native application name when DATAC runs from a Python interpreter."""

from ctypes import CDLL, c_char_p, c_void_p


def set_application_name(name):
    """Set the process and in-memory bundle names before Cocoa builds the menu."""
    # Load Foundation so its classes are available through the Objective-C runtime.
    foundation = CDLL("/System/Library/Frameworks/Foundation.framework/Foundation")
    runtime = CDLL("/usr/lib/libobjc.A.dylib")
    runtime.objc_getClass.argtypes = [c_char_p]
    runtime.objc_getClass.restype = c_void_p
    runtime.sel_registerName.argtypes = [c_char_p]
    runtime.sel_registerName.restype = c_void_p

    def send(receiver, selector, *arguments, types=(), result=c_void_p):
        message = runtime["objc_msgSend"]
        message.argtypes = [c_void_p, c_void_p, *types]
        message.restype = result
        return message(receiver, runtime.sel_registerName(selector), *arguments)

    pool = send(runtime.objc_getClass(b"NSAutoreleasePool"), b"new")
    try:
        string_class = runtime.objc_getClass(b"NSString")
        title = send(string_class, b"stringWithUTF8String:", name.encode(), types=(c_char_p,))
        key = send(string_class, b"stringWithUTF8String:", b"CFBundleName", types=(c_char_p,))
        bundle = send(runtime.objc_getClass(b"NSBundle"), b"mainBundle")
        info = send(bundle, b"infoDictionary")
        send(info, b"setObject:forKey:", title, key, types=(c_void_p, c_void_p), result=None)
        process = send(runtime.objc_getClass(b"NSProcessInfo"), b"processInfo")
        send(process, b"setProcessName:", title, types=(c_void_p,), result=None)
    finally:
        send(pool, b"drain", result=None)
