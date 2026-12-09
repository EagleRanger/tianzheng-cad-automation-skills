using System;

// Same signed-ray definition as check_leader_angle.py. No supplementary angle.
public static class LeaderJointMath
{
    public static double Angle(double[] anchor, double[] elbow, double[] bearing)
    {
        foreach (var p in new[] { anchor, elbow, bearing })
            if (p == null || p.Length < 2 || double.IsNaN(p[0]) || double.IsNaN(p[1]) ||
                double.IsInfinity(p[0]) || double.IsInfinity(p[1]))
                throw new ArgumentException("NONFINITE_POINT");
        double ux = anchor[0] - elbow[0], uy = anchor[1] - elbow[1];
        double vx = bearing[0] - elbow[0], vy = bearing[1] - elbow[1];
        double lu = Math.Sqrt(ux * ux + uy * uy), lv = Math.Sqrt(vx * vx + vy * vy);
        if (lu < 1e-8 || lv < 1e-8) throw new ArgumentException("ZERO_LEG");
        return Math.Acos(Math.Max(-1, Math.Min(1, (ux * vx + uy * vy) / (lu * lv)))) * 180 / Math.PI;
    }
    public static bool Accept(double angle)
    {
        return !double.IsNaN(angle) && angle >= 90 - 1e-6 && angle < 180 - 1e-6;
    }

    // Inputs are actual display-part extents already measured in the paper plane.
    // Each row owns its fragments (including superscripts) exactly once.
    public static double[][] TextRows(double[] e, double[] t, double[][] boxes, int[][] groups, double tol)
    {
        if (!(tol >= 0) || double.IsInfinity(tol) || boxes.Length == 0 || groups.Length == 0)
            throw new ArgumentException("PENDING_TEXT_ROW_EVIDENCE");
        double dx=t[0]-e[0], dy=t[1]-e[1], len=Math.Sqrt(dx*dx+dy*dy);
        if (!(len>1e-9) || double.IsInfinity(len) || Math.Abs(dy)>tol)
            throw new ArgumentException("PENDING_TEXT_BEARING_NOT_HORIZONTAL");
        var used=new bool[boxes.Length]; var result=new double[groups.Length][];
        for(int j=0;j<groups.Length;j++) {
            double near=double.PositiveInfinity, far=double.NegativeInfinity;
            if(groups[j].Length==0) throw new ArgumentException("PENDING_EMPTY_TEXT_ROW");
            foreach(int i in groups[j]) {
                if(i<0 || i>=boxes.Length || used[i]) throw new ArgumentException("PENDING_AMBIGUOUS_TEXT_ROW");
                used[i]=true; var b=boxes[i];
                if(b.Length!=4 || !(b[2]>=b[0] && b[3]>=b[1]) || Array.Exists(b,double.IsInfinity))
                    throw new ArgumentException("PENDING_INVALID_TEXT_EXTENT");
                foreach(double x in new[]{b[0],b[2]}) foreach(double y in new[]{b[1],b[3]}) {
                    double s=((x-e[0])*dx+(y-e[1])*dy)/len;
                    near=Math.Min(near,s); far=Math.Max(far,s);
                }
            }
            result[j]=new[]{near,far,len-far};
        }
        if(Array.IndexOf(used,false)>=0) throw new ArgumentException("PENDING_UNASSIGNED_TEXT_FRAGMENT");
        return result;
    }

    public static bool SegmentHitsBox(double[] a, double[] b, double[] box)
    {
        double first = 0, last = 1;
        for (int axis = 0; axis < 2; axis++)
        {
            double direction = b[axis] - a[axis];
            if (Math.Abs(direction) < 1e-12)
            {
                if (a[axis] < box[axis] || a[axis] > box[axis + 2]) return false;
                continue;
            }
            double entry = (box[axis] - a[axis]) / direction;
            double exit = (box[axis + 2] - a[axis]) / direction;
            first = Math.Max(first, Math.Min(entry, exit));
            last = Math.Min(last, Math.Max(entry, exit));
            if (first > last) return false;
        }
        return true;
    }

    public static bool SegmentHitsCircle(double[] a, double[] b, double[] circle)
    {
        double dx = b[0] - a[0], dy = b[1] - a[1];
        double lengthSquared = dx*dx + dy*dy;
        double parameter = lengthSquared > 0
            ? Math.Max(0, Math.Min(1, ((circle[0] - a[0])*dx + (circle[1] - a[1])*dy)/lengthSquared))
            : 0;
        double x = circle[0] - a[0] - parameter*dx, y = circle[1] - a[1] - parameter*dy;
        return x*x + y*y <= circle[2]*circle[2];
    }

    public static double[] ElevationOffset(double[] tip, double[][] boxes)
    {
        if(boxes.Length==0)throw new ArgumentException("PENDING_ELEVATION_TEXT");
        double lo=double.PositiveInfinity,hi=double.NegativeInfinity,bottom=lo,top=hi;
        foreach(var b in boxes){
            if(b.Length!=4 || !(b[0]<=b[2] && b[1]<=b[3]) || Array.Exists(b,double.IsInfinity))
                throw new ArgumentException("PENDING_ELEVATION_TEXT_EXTENT");
            lo=Math.Min(lo,b[0]); hi=Math.Max(hi,b[2]); bottom=Math.Min(bottom,b[1]);top=Math.Max(top,b[3]);
        }
        double height=top-bottom;
        if(!(height>1e-8))throw new ArgumentException("PENDING_ELEVATION_DISPLAY_HEIGHT");
        return new[]{((lo+hi)/2-tip[0])/height,(bottom-tip[1])/height};
    }
}
