using System;
using Autodesk.AutoCAD.DatabaseServices;

// Explicit, non-annotative AcDbDimension overrides on a verified model-space viewport.
// Callers supply approved PAPER millimetres. Effective model-space overrides are never inputs here.
public static class AcadPaperLengths
{
    public static double Model(double paperMm, double modelUnitsPerPaperMm)
    {
        if (Double.IsNaN(paperMm) || Double.IsInfinity(paperMm) ||
            Double.IsNaN(modelUnitsPerPaperMm) || Double.IsInfinity(modelUnitsPerPaperMm) ||
            modelUnitsPerPaperMm <= 0)
            throw new ArgumentOutOfRangeException("paper size / viewport scale");
        return paperMm * modelUnitsPerPaperMm;
    }

    private static void CheckExplicit(Dimension dim)
    {
        if (dim.Dimscale != 1 || dim.Annotative == AnnotativeStates.True)
            throw new InvalidOperationException("Expected a non-annotative AcDb dimension with DIMSCALE=1");
    }

    public static object ReadEffective(Dimension dim)
    {
        return new { dim.Dimscale, dim.Dimtxt, dim.Dimasz, dim.Dimgap, dim.Dimexo, dim.Dimexe };
    }

    public static void ApplyLabel(Dimension dim, double factor, double textMm, double arrowMm, double gapMm)
    {
        CheckExplicit(dim);
        dim.Dimtxt = Model(textMm, factor);
        dim.Dimasz = Model(arrowMm, factor);
        dim.Dimgap = Model(gapMm, factor);
    }

    public static void ApplyExtensions(Dimension dim, double factor, double offsetMm, double beyondMm)
    {
        CheckExplicit(dim);
        if (offsetMm < 0 || beyondMm < 0) throw new ArgumentOutOfRangeException("extension length");
        dim.Dimexo = Model(offsetMm, factor);
        dim.Dimexe = Model(beyondMm, factor);
    }
}
