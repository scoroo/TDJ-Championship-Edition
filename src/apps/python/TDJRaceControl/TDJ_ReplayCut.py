# -*- coding: utf-8 -*-
"""TDJ experimental version-16 Assetto Corsa replay cutter.

Pure Python >= 3.3. Originals are never modified. The layout is confirmed
against TDJ's two uploaded single-car v16 examples. Refuse unsupported layouts.
"""
import os
import struct
import sys

STATIC_RECORD = 220  # legacy v16 variant; some CSP clips use 4-byte frame timing records
CAR_RECORD = 288
MAX_SOURCE_SIZE = 125 * 1024 * 1024
MAX_FRAMES = 300000

class UnsupportedReplay(ValueError):
    pass


def _u32(data, offset):
    if offset < 0 or offset + 4 > len(data):
        raise UnsupportedReplay('Unexpected end of replay')
    return struct.unpack_from('<I', data, offset)[0]


def _read_string_end(data, offset):
    size = _u32(data, offset)
    if size > 2048 or offset + 4 + size > len(data):
        raise UnsupportedReplay('Invalid replay string')
    return offset + 4 + size


def parse(data):
    """Validate a v16 replay; support both 4- and 220-byte time records.

    The source .acreplay frame table is format-dependent. Refusing to infer a
    220-byte stride for 4-byte CSP clips previously made their save/cut fail.
    All car streams, metadata, timing and trailer must agree before editing.
    """
    if len(data) < 200 or len(data) > MAX_SOURCE_SIZE:
        raise UnsupportedReplay('Unsupported file size')
    if _u32(data, 0) != 16:
        raise UnsupportedReplay('Only Assetto Corsa replay v16 is supported')
    off = 12
    for _ in range(3):
        off = _read_string_end(data, off)
    cars = _u32(data, off)
    if not 1 <= cars <= 32:
        raise UnsupportedReplay('Unsupported number of cars')
    count_off = off + 4
    frames = _u32(data, count_off)
    alternate = _u32(data, count_off + 4)
    if frames < 2 or frames > MAX_FRAMES or frames != alternate:
        raise UnsupportedReplay('Frame counts do not agree')
    static_start = count_off + 12
    problems = []
    for stride in (4, 220):
        static_end = static_start + frames * stride
        if static_end >= len(data):
            continue
        try:
            duration_us = 0
            for i in range(frames):
                us = _u32(data, static_start + i * stride)
                if not 1000 <= us <= 1000000:
                    raise UnsupportedReplay('Unexpected frame timing')
                duration_us += us
            off = static_end
            records = []
            for _ in range(cars):
                meta_start = off
                off = _read_string_end(data, off)   # vehicle model
                off = _read_string_end(data, off)   # driver
                off = _read_string_end(data, off)   # nation
                off += 4                           # unknown
                off = _read_string_end(data, off)   # skin name
                frame_count_at = off
                if _u32(data, off) != frames:
                    raise UnsupportedReplay('Vehicle frame counts do not agree')
                off += 4
                wheels = _u32(data, off)
                if not 0 <= wheels <= 8:
                    raise UnsupportedReplay('Invalid vehicle metadata')
                off += 4 + 16
                stream_start = off
                off += frames * CAR_RECORD
                if off > len(data):
                    raise UnsupportedReplay('Truncated vehicle frame stream')
                records.append({'meta_start': meta_start,
                                'count_at': frame_count_at,
                                'stream_start': stream_start, 'stream_end': off})
            trailer = data[off:]
            if len(trailer) != 12 or trailer != b'\0' * 12:
                raise UnsupportedReplay('Unknown replay trailer; original kept')
            return {'count_offset': count_off, 'frames': frames, 'cars': cars,
                    'static_start': static_start, 'static_end': static_end,
                    'static_stride': stride, 'car_records': records, 'trailer': trailer,
                    'total_seconds': duration_us / 1000000.0}
        except (UnsupportedReplay, ValueError) as exc:
            problems.append('%d-byte frame layout: %s' % (stride, str(exc)))
    raise UnsupportedReplay('Unsupported replay layout: ' + '; '.join(problems))


def cut_bytes(data, from_frame):
    meta = parse(data)
    n = meta['frames']
    if from_frame < 0 or from_frame >= n-1:
        raise UnsupportedReplay('Empty or invalid cut range')
    new_n = n - from_frame
    st = meta['static_start'] + from_frame*meta['static_stride']
    parts = [data[:meta['count_offset']], struct.pack('<II',new_n,new_n),
             data[meta['count_offset']+8:meta['static_start']],
             data[st:meta['static_end']]]
    for car in meta['car_records']:
        parts.extend([data[car['meta_start']:car['count_at']],
                      struct.pack('<I',new_n),
                      data[car['count_at']+4:car['stream_start']],
                      data[car['stream_start']+from_frame*CAR_RECORD:car['stream_end']]])
    parts.append(meta['trailer'])
    out = b''.join(parts)
    trimmed = parse(out)
    if trimmed['frames'] != new_n or trimmed['cars'] != meta['cars']:
        raise UnsupportedReplay('Output integrity check failed')
    return out


def start_for_duration(data, target_seconds):
    meta = parse(data)
    try:
        desired = float(target_seconds)
    except (TypeError, ValueError):
        raise UnsupportedReplay('Invalid duration')
    if desired < .2:
        raise UnsupportedReplay('Recording is too short to trim')
    available = meta['total_seconds']
    if desired > available + .4:
        raise UnsupportedReplay('Replay buffer is shorter than marked round')
    if desired >= available - .25:
        return 0
    need = desired * 1000000.0
    elapsed = 0
    n = meta['frames']
    for index in range(n - 1, 0, -1):
        elapsed += _u32(data, meta['static_start']+index*meta['static_stride'])
        if elapsed >= need:
            return index
    return 0


def overlap_cut_frame(previous, later):
    first = parse(previous)
    second = parse(later)
    if first['cars'] != second['cars'] or first['frames'] >= second['frames']:
        raise UnsupportedReplay('Samples have incompatible car count or length')
    n = first['frames']
    if first['static_stride'] != second['static_stride']:
        raise UnsupportedReplay('Replay frame timing formats differ')
    stride = first['static_stride']
    start_a = first['static_start']
    start_b = second['static_start']
    if (previous[start_a:first['static_end']] !=
            later[start_b:start_b+n*stride]):
        raise UnsupportedReplay('First replay is not a frame prefix of second')
    for ac, bc in zip(first['car_records'],second['car_records']):
        # One end-of-clip marker can change in the last frame of the first file.
        a=previous[ac['stream_start']:ac['stream_start']+(n-1)*CAR_RECORD]
        b=later[bc['stream_start']:bc['stream_start']+(n-1)*CAR_RECORD]
        if a != b:
            raise UnsupportedReplay('Car physics frames do not match')
    return n


def save_cut(source_path, dest_path, from_frame=None, seconds=None):
    source_size = os.stat(source_path).st_size
    if source_size > MAX_SOURCE_SIZE:
        raise UnsupportedReplay('File exceeds size limit')
    with open(source_path, 'rb') as stream:
        raw = stream.read()
    if seconds is not None:
        from_frame = start_for_duration(raw, seconds)
    if from_frame is None:
        raise UnsupportedReplay('Cut position not supplied')
    output = cut_bytes(raw, from_frame) if from_frame else raw
    if os.path.abspath(source_path).lower() == os.path.abspath(dest_path).lower():
        raise UnsupportedReplay('Refusing to overwrite original replay')
    with open(dest_path + '.tmp', 'wb') as target:
        target.write(output)
    with open(dest_path + '.tmp', 'rb') as check:
        test = check.read()
    if test != output:
        raise UnsupportedReplay('Written file did not match memory')
    parse(test)
    os.rename(dest_path + '.tmp',dest_path)
    return {'source_frames':parse(raw)['frames'], 'trimmed_frames':parse(test)['frames'],
            'seconds':parse(test)['total_seconds'], 'first_frame':from_frame,
            'output_path':dest_path}



def cut_span_bytes(data, start, end):
    """Safe [start,end) range extraction with frame counts rewritten for all cars."""
    m = parse(data)
    if not (0 <= start < end <= m['frames']) or end-start < 2:
        raise UnsupportedReplay('Invalid replay range')
    new_n=end-start
    parts = [data[:m['count_offset']], struct.pack('<II', new_n, new_n),
             data[m['count_offset']+8:m['static_start']],
             data[m['static_start']+start*m['static_stride']:m['static_start']+end*m['static_stride']]]
    for car in m['car_records']:
        parts.extend([data[car['meta_start']:car['count_at']],
                      struct.pack('<I', new_n),
                      data[car['count_at']+4:car['stream_start']],
                      data[car['stream_start']+start*CAR_RECORD:car['stream_start']+end*CAR_RECORD]])
    parts.append(m['trailer'])
    result=b''.join(parts)
    assert parse(result)['frames'] == new_n
    return result


def _match_cars(a, am, ai, b, bm, bi, n):
    """Check overlap while tolerating one end-marker frame in earlier recording."""
    if n<3:
        return False
    for ac,bc in zip(am['car_records'],bm['car_records']):
        # Data up to the last frame is identical. CSP may alter the final
        # car frame of a saved segment when writing its end marker.
        for j in range(n-1):
            aa = a[ac['stream_start']+(ai+j)*CAR_RECORD:ac['stream_start']+(ai+j+1)*CAR_RECORD]
            bb = b[bc['stream_start']+(bi+j)*CAR_RECORD:bc['stream_start']+(bi+j+1)*CAR_RECORD]
            if aa != bb:
                return False
    return True


def join_bytes(a, b):
    """Join successive overlapping CSP buffers; never guess across missing frames.

    Does not stitch a changed car roster or mismatched physics. If clips don't
    share verified frames, call raises and all originals must be retained.
    """
    am,bm=parse(a),parse(b)
    if am['cars']!=bm['cars'] or a[:am['count_offset']]!=b[:bm['count_offset']]:
        raise UnsupportedReplay('Replay session or driver count changed between clips')
    for ac,bc in zip(am['car_records'],bm['car_records']):
        if (a[ac['meta_start']:ac['stream_start']] !=
            b[bc['meta_start']:bc['stream_start']]):
            # counts differ: compare only metadata, skipping frame count.
            if (a[ac['meta_start']:ac['count_at']] != b[bc['meta_start']:bc['count_at']] or
                a[ac['count_at']+4:ac['stream_start']] != b[bc['count_at']+4:bc['stream_start']]):
                raise UnsupportedReplay('Driver roster or car model changed')
    ast=a[am['static_start']:am['static_end']]
    bst=b[bm['static_start']:bm['static_end']]
    # New clip starts somewhere inside previous clip, potentially at the
    # beginning during the initial under-filled rolling buffer.
    if am['static_stride'] != bm['static_stride']:
        raise UnsupportedReplay('Replay frame timing formats differ')
    stride=am['static_stride']
    needle=bst[:stride*3]
    start=0
    while True:
        off=ast.find(needle,start)
        if off<0:break
        start=off+stride
        if off%stride:continue
        ai=off//stride
        n=min(am['frames']-ai,bm['frames'])
        if n<3:continue
        if (ast[ai*stride:(ai+n)*stride] == bst[:n*stride]
                and _match_cars(a,am,ai,b,bm,0,n)):
            if ai+n < am['frames']:
                # b was wholly contained in a and did not extend the run.
                return a
            if ai==0:
                return b
            # Keep previous frames before overlap, newer frames from b.
            count=ai+bm['frames']
            if count>MAX_FRAMES:raise UnsupportedReplay('Too many frames')
            parts=[a[:am['count_offset']],struct.pack('<II',count,count),
                   a[am['count_offset']+8:am['static_start']],
                   ast[:ai*stride],bst]
            for ac,bc in zip(am['car_records'],bm['car_records']):
                parts.extend([a[ac['meta_start']:ac['count_at']],struct.pack('<I',count),
                              a[ac['count_at']+4:ac['stream_start']],
                              a[ac['stream_start']:ac['stream_start']+ai*CAR_RECORD],
                              b[bc['stream_start']:bc['stream_end']]])
            parts.append(am['trailer'])
            result=b''.join(parts)
            if len(result)>MAX_SOURCE_SIZE:raise UnsupportedReplay('Merged recording exceeds safe size')
            parse(result)
            return result
    raise UnsupportedReplay('No verified overlap; recording parts kept separately')


def extract_marked_bytes(data, duration_seconds, tail_seconds=0.0):
    """Extract a window ending tail_seconds before last replay frame."""
    meta=parse(data)
    duration=float(duration_seconds)
    tail=max(0.0,float(tail_seconds))
    if duration<.2:raise UnsupportedReplay('Recording interval too short')
    if duration + tail > meta['total_seconds']+.20:
        raise UnsupportedReplay('Beginning of round missing from CSP replay buffer')
    end=meta['frames']
    elapsed=0.0
    while end>2 and elapsed+1e-6<tail:
        end-=1
        elapsed+=_u32(data,meta['static_start']+end*meta['static_stride'])/1000000.0
    needed=duration
    start=end
    duration_found=0.0
    while start>0 and duration_found+1e-6<needed:
        start-=1
        duration_found+=_u32(data,meta['static_start']+start*meta['static_stride'])/1000000.0
    if duration_found + .20 < needed:
        raise UnsupportedReplay('Beginning of round missing from saved parts')
    return cut_span_bytes(data,start,end),{'start_frame':start,'end_frame':end,'frames':end-start,
                                            'seconds':duration_found,'tail_seconds':tail}


def save_joined_window(parts, destination, duration_seconds, tail_seconds=0.0):
    """Join verified raw CSP buffers, trim requested interval, preserve all sources."""
    if not parts:raise UnsupportedReplay('No clips captured')
    if len(parts)>50:raise UnsupportedReplay('Too many segments')
    joined=None
    consumed=0
    for path in parts:
        if os.path.getsize(path)>MAX_SOURCE_SIZE:
            raise UnsupportedReplay('Large replay segment; original preserved')
        with open(path,'rb') as stream:raw=stream.read()
        joined=raw if joined is None else join_bytes(joined,raw)
        consumed+=1
    output,details=extract_marked_bytes(joined,duration_seconds,tail_seconds)
    if os.path.exists(destination):raise UnsupportedReplay('Named destination already exists')
    temporary=destination+'.tmp'
    try:
        with open(temporary,'wb') as target:target.write(output)
        with open(temporary,'rb') as check:
            if parse(check.read())['frames']!=details['frames']:
                raise UnsupportedReplay('Saved segment verification failed')
        os.rename(temporary,destination)
    finally:
        if os.path.isfile(temporary):os.remove(temporary)
    return {'parts':consumed,'trimmed_frames':details['frames'],
            'seconds':details['seconds'], 'first_frame':details['start_frame'],
            'named_number':0,'source_frames':parse(joined)['frames'],
            'output_path':destination}

def main(argv):
    if len(argv)==5 and argv[1]=='--remove-overlap':
        with open(argv[2], 'rb') as f: old=f.read()
        with open(argv[3], 'rb') as f: new=f.read()
        start=overlap_cut_frame(old,new)
        result=save_cut(argv[3],argv[4],from_frame=start)
        print('Overlapping initial frames: %d' % start)
    elif len(argv)==5 and argv[1]=='--last-seconds':
        result=save_cut(argv[3],argv[4],seconds=float(argv[2]))
    else:
        print('Usage:')
        print('  python TDJ_ReplayCut.py --remove-overlap first.acreplay second.acreplay output.acreplay')
        print('  python TDJ_ReplayCut.py --last-seconds 10 input.acreplay output.acreplay')
        return 2
    for name,value in result.items():
        print(name,':',value)
    return 0

if __name__=='__main__':
    try:
        sys.exit(main(sys.argv))
    except (UnsupportedReplay, OSError, IOError) as err:
        sys.stderr.write('ERROR: '+str(err)+'\n')
        sys.exit(1)
